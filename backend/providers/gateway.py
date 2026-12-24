"""Production AI Gateway: durable reservations, circuit breakers, retries, redaction, and injection defense."""

from __future__ import annotations

import datetime as dt
import inspect
import random
import re
import threading
import time
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.config import Settings
from backend.engine.governor import (
    BudgetLimitReached,
    FatalApiError,
    Reservation,
    UsageGovernor,
    classify_exception,
    compute_conservative_reservation,
)
from backend.providers.base import AIProvider
from backend.providers.llm_client import UnknownPricingError, get_model_pricing_rates


_SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
    re.compile(r"(?i)bearer\s+[0-9A-Za-z\-_.=]{16,}"),
    re.compile(r"(?i)(?:api[_-]?key|token|secret)\s*[:=]\s*['\"]?[^\s'\",;]{8,}['\"]?"),
)

_INJECTION_PATTERNS = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|above|prior)\s+instructions"),
    re.compile(r"(?i)<\|im_start\|>|<\|im_end\|>|\[INST\]|\[/INST\]"),
    re.compile(r"(?i)^\s*(?:system|developer)\s*:\s*", re.MULTILINE),
)


def redact_secrets(text: str) -> str:
    """Redact API keys, Bearer tokens, and secret credentials from logs and error messages."""
    out = str(text or "")
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def sanitize_untrusted_text(text: str) -> str:
    """Neutralize common prompt-injection control sequences and escape boundary tags."""
    out = str(text or "")
    for pat in _INJECTION_PATTERNS:
        out = pat.sub("[sanitized]", out)
    out = re.sub(r"(?i)</?\s*untrusted_data\s*>", "[tag_stripped]", out)
    return out


def wrap_untrusted_data(text: str) -> str:
    """Sanitize and wrap untrusted text in structural <untrusted_data> boundaries."""
    return f"<untrusted_data>{sanitize_untrusted_text(text)}</untrusted_data>"


def sanitize_context_for_llm(ctx: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow-safe copy of ctx with untrusted text fields wrapped in <untrusted_data> boundaries."""
    safe = dict(ctx)
    if isinstance(safe.get("request"), dict):
        req = dict(safe["request"])
        req["question"] = wrap_untrusted_data(req.get("question", ""))
        safe["request"] = req
    if isinstance(safe.get("campaign_brief"), dict):
        brief = dict(safe["campaign_brief"])
        brief["content"] = wrap_untrusted_data(brief.get("content", ""))
        safe["campaign_brief"] = brief
    if isinstance(safe.get("ads"), list):
        safe["ads"] = [
            {
                **a,
                "headline": wrap_untrusted_data(a.get("headline", "")),
                "ad_copy": wrap_untrusted_data(a.get("ad_copy", "")),
            }
            for a in safe["ads"]
        ]
    return safe


class CircuitOpenError(RuntimeError):
    """Raised when a provider's circuit breaker is open due to recent failures."""


class DurableUsageGovernor(UsageGovernor):
    """Per-attempt durable PostgreSQL/SQLite-backed UsageGovernor for cross-replica safety."""

    def __init__(
        self,
        *,
        adapter: StorageAdapter,
        settings: Settings,
        workspace_id: str,
        base_request_id: str,
        provider_id: str,
        default_model: str,
        allow_unpriced_models: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> None:
        super().__init__(
            max_api_calls=settings.max_api_calls,
            max_total_tokens=settings.max_total_tokens,
            max_cost_usd=settings.max_cost_usd,
        )
        self._adapter = adapter
        self._settings = settings
        self._workspace_id = workspace_id
        self._base_request_id = base_request_id
        self._provider_id = provider_id
        self._default_model = default_model
        self._allow_unpriced_models = allow_unpriced_models
        self._cancel_event = cancel_event
        self._attempt_seq = 0
        self._seq_lock = threading.Lock()
        self.reservation_ids: list[str] = []

    def reserve(
        self, est_tokens: int = 12000, est_cost_usd: float = 0.01, *, model: str | None = None
    ) -> Reservation:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise RuntimeError("AI request cancelled before provider dispatch.")

        target_model = model or self._default_model
        rates = get_model_pricing_rates(target_model)
        if rates is None and not self._allow_unpriced_models:
            raise UnknownPricingError(
                f"Model '{target_model}' has unknown pricing and paid inference is blocked."
            )
        if rates is None:
            raise UnknownPricingError(
                f"Model '{target_model}' has unknown pricing and paid inference is blocked."
            )

        with self._seq_lock:
            self._attempt_seq += 1
            seq = self._attempt_seq

        attempt_req_id = f"{self._base_request_id}:att_{seq}"
        rec = self._adapter.reserve_ai_budget(
            workspace_id=self._workspace_id,
            request_id=attempt_req_id,
            provider=self._provider_id,
            model=target_model,
            est_tokens=est_tokens,
            est_cost_usd=est_cost_usd,
            global_max_calls=self._settings.max_api_calls,
            global_max_tokens=self._settings.max_total_tokens,
            global_max_cost_usd=self._settings.max_cost_usd,
            global_max_concurrent=self._settings.max_concurrent_ai_requests,
            global_rate_limit_per_minute=self._settings.global_rate_limit_per_minute,
        )
        rid = str(rec["reservation_id"])
        self.reservation_ids.append(rid)
        return Reservation(reservation_id=rid, calls=1, est_tokens=est_tokens, est_cost_usd=est_cost_usd)

    def reconcile(
        self,
        res: Reservation,
        actual_usage: dict[str, Any] | None,
        actual_cost_usd: float | None = None,
        failed: bool = False,
    ) -> None:
        toks = int((actual_usage or {}).get("total_tokens") or 0) if actual_usage else None
        if failed or actual_cost_usd is None:
            # Never release potentially consumed budget on timeout, cancellation, or ambiguous failure
            self._adapter.settle_ai_reservation(
                reservation_id=res.reservation_id,
                actual_tokens=toks,
                actual_cost_usd=None,
                status="failed_unknown",
            )
            return
        self._adapter.settle_ai_reservation(
            reservation_id=res.reservation_id,
            actual_tokens=toks,
            actual_cost_usd=float(actual_cost_usd),
            status="settled",
        )


class AIGateway:
    """Coordinates durable workspace budget reservations, circuit breakers, retries, and fallback."""

    def __init__(
        self,
        adapter: StorageAdapter,
        settings: Settings,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
        max_retries: int = 2,
        base_backoff_s: float = 0.25,
    ) -> None:
        self._adapter = adapter
        self._settings = settings
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._max_retries = max_retries
        self._base_backoff_s = base_backoff_s
        self._cb_lock = threading.Lock()

    def _check_circuit(self, provider_id: str) -> None:
        allowed, state = self._adapter.try_acquire_circuit_probe(
            provider_id, cooldown_seconds=self._cooldown_seconds
        )
        if not allowed:
            raise CircuitOpenError(
                f"Provider '{provider_id}' circuit breaker is {state} (probe already active or cooldown pending)."
            )

    def _record_success(self, provider_id: str) -> None:
        self._adapter.record_circuit_outcome(
            provider_id,
            success=True,
            failure_threshold=self._failure_threshold,
            cooldown_seconds=self._cooldown_seconds,
        )

    def _record_failure(self, provider_id: str) -> None:
        self._adapter.record_circuit_outcome(
            provider_id,
            success=False,
            failure_threshold=self._failure_threshold,
            cooldown_seconds=self._cooldown_seconds,
        )

    @staticmethod
    def _supports_governor_kwarg(provider: AIProvider) -> bool:
        try:
            sig = inspect.signature(provider.generate_plan)
            return "governor" in sig.parameters
        except (TypeError, ValueError):
            return False

    def execute_live_plan(
        self,
        *,
        workspace_id: str,
        request_id: str,
        primary_provider: AIProvider,
        fallback_provider: AIProvider | None,
        request: dict[str, Any],
        ctx: dict[str, Any],
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Reserve durable per-attempt workspace budget, execute with atomic circuit-breaker/retries/fallback, and settle."""
        quota = self._adapter.get_ai_quota(
            workspace_id,
            default_calls=self._settings.max_api_calls,
            default_tokens=self._settings.max_total_tokens,
            default_cost_usd=self._settings.max_cost_usd,
        )
        safe_ctx = sanitize_context_for_llm(ctx)

        providers_to_try: list[AIProvider] = [primary_provider]
        if fallback_provider is not None and fallback_provider.is_configured():
            providers_to_try.append(fallback_provider)

        last_exc: Exception | None = None
        for idx, prov in enumerate(providers_to_try):
            pid = prov.provider_name
            model_name = (
                getattr(prov, "_model_name", None)
                or self._settings.ai_model
                or self._settings.gemini_model
            )

            # Validate pricing for each provider/model (including fallback) before acquiring circuit or reserving
            if get_model_pricing_rates(model_name) is None:
                err = UnknownPricingError(
                    f"Model '{model_name}' for provider '{pid}' has unknown pricing and paid inference is blocked."
                )
                last_exc = err
                if idx == 0 and len(providers_to_try) == 1:
                    raise err
                continue

            try:
                self._check_circuit(pid)
            except CircuitOpenError as cb_exc:
                last_exc = cb_exc
                continue

            dur_gov = DurableUsageGovernor(
                adapter=self._adapter,
                settings=self._settings,
                workspace_id=workspace_id,
                base_request_id=f"{request_id}:{pid}",
                provider_id=pid,
                default_model=model_name,
                allow_unpriced_models=bool(quota.get("allow_unpriced_models", False)),
                cancel_event=cancel_event,
            )
            accepts_gov = self._supports_governor_kwarg(prov)
            if not accepts_gov and self._settings.environment in ("production", "staging"):
                raise FatalApiError(
                    f"Paid production provider '{pid}' must accept a DurableUsageGovernor."
                )

            for attempt in range(self._max_retries + 1):
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("AI request cancelled.")

                mock_res: Reservation | None = None
                try:
                    if accepts_gov:
                        result = prov.generate_plan(request, safe_ctx, governor=dur_gov)
                    else:
                        est_tok, est_cost = compute_conservative_reservation(
                            model_name, len(str(request.get("question") or "")) + 2000
                        )
                        mock_res = dur_gov.reserve(est_tokens=est_tok, est_cost_usd=est_cost, model=model_name)
                        result = prov.generate_plan(request, safe_ctx)
                        usages = (result.get("ai_usage") or {}).get("usages") or []
                        tot_tokens = sum(int(u.get("total_tokens") or 0) for u in usages) if usages else None
                        costs = [u.get("estimated_cost_usd") for u in usages if u.get("estimated_cost_usd") is not None]
                        tot_cost = round(sum(float(c) for c in costs), 8) if (usages and len(costs) == len(usages)) else None
                        dur_gov.reconcile(
                            mock_res,
                            {"total_tokens": tot_tokens} if tot_tokens is not None else None,
                            actual_cost_usd=tot_cost,
                            failed=(tot_cost is None),
                        )

                    self._record_success(pid)
                    if idx > 0:
                        result["used_fallback"] = True
                    return result
                except (BudgetLimitReached, FatalApiError, UnknownPricingError) as fatal:
                    if mock_res is not None:
                        dur_gov.reconcile(mock_res, None, actual_cost_usd=None, failed=True)
                    self._record_failure(pid)
                    raise type(fatal)(redact_secrets(str(fatal))) from fatal
                except Exception as exc:
                    if mock_res is not None:
                        # Never release potentially consumed budget on timeout/cancellation/ambiguous error
                        dur_gov.reconcile(mock_res, None, actual_cost_usd=None, failed=True)
                    last_exc = exc
                    _, retryable, retry_after = classify_exception(exc)
                    if retryable and attempt < self._max_retries:
                        delay = retry_after if retry_after is not None else (
                            self._base_backoff_s * (2 ** attempt) + random.uniform(0, 0.05)
                        )
                        time.sleep(min(delay, 2.0))
                        continue
                    self._record_failure(pid)
                    break

        if isinstance(last_exc, UnknownPricingError):
            raise last_exc
        raise RuntimeError(f"All AI providers failed: {redact_secrets(str(last_exc))}")
