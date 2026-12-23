"""Production AI Gateway: durable reservations, circuit breakers, retries, redaction, and injection defense."""

from __future__ import annotations

import datetime as dt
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
    """Neutralize common prompt-injection control sequences in untrusted campaign/ad copy."""
    out = str(text or "")
    for pat in _INJECTION_PATTERNS:
        out = pat.sub("[sanitized]", out)
    return out


def sanitize_context_for_llm(ctx: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow-safe copy of ctx with untrusted text fields sanitized against prompt injection."""
    safe = dict(ctx)
    if isinstance(safe.get("request"), dict):
        req = dict(safe["request"])
        req["question"] = sanitize_untrusted_text(req.get("question", ""))
        safe["request"] = req
    if isinstance(safe.get("campaign_brief"), dict):
        brief = dict(safe["campaign_brief"])
        brief["content"] = sanitize_untrusted_text(brief.get("content", ""))
        safe["campaign_brief"] = brief
    if isinstance(safe.get("ads"), list):
        safe["ads"] = [
            {
                **a,
                "headline": sanitize_untrusted_text(a.get("headline", "")),
                "ad_copy": sanitize_untrusted_text(a.get("ad_copy", "")),
            }
            for a in safe["ads"]
        ]
    return safe


class CircuitOpenError(RuntimeError):
    """Raised when a provider's circuit breaker is open due to recent failures."""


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
        with self._cb_lock:
            states = self._adapter.list_provider_health()
            st = states.get(provider_id)
            if not st or st.get("state") != "open":
                return
            opened_until = st.get("opened_until")
            now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
            if opened_until and now_iso < str(opened_until):
                raise CircuitOpenError(f"Provider '{provider_id}' circuit breaker is open until {opened_until}.")
            # Cooldown elapsed -> transition to half_open
            self._adapter.save_provider_health(
                provider_id,
                {**st, "state": "half_open", "updated_at": now_iso},
            )

    def _record_success(self, provider_id: str) -> None:
        with self._cb_lock:
            now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
            self._adapter.save_provider_health(
                provider_id,
                {
                    "state": "closed",
                    "failure_count": 0,
                    "last_failure_at": None,
                    "opened_until": None,
                    "updated_at": now_iso,
                },
            )

    def _record_failure(self, provider_id: str) -> None:
        with self._cb_lock:
            states = self._adapter.list_provider_health()
            prev = states.get(provider_id, {})
            fails = int(prev.get("failure_count", 0)) + 1
            now = dt.datetime.now(dt.timezone.utc)
            now_iso = now.isoformat()
            is_open = fails >= self._failure_threshold
            opened_until = (now + dt.timedelta(seconds=self._cooldown_seconds)).isoformat() if is_open else None
            self._adapter.save_provider_health(
                provider_id,
                {
                    "state": "open" if is_open else "closed",
                    "failure_count": fails,
                    "last_failure_at": now_iso,
                    "opened_until": opened_until,
                    "updated_at": now_iso,
                },
            )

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
        """Reserve durable workspace budget, execute with retries/circuit-breaker/fallback, and settle."""
        model_name = getattr(primary_provider, "_model_name", None) or self._settings.ai_model or self._settings.gemini_model
        quota = self._adapter.get_ai_quota(
            workspace_id,
            default_calls=self._settings.max_api_calls,
            default_tokens=self._settings.max_total_tokens,
            default_cost_usd=self._settings.max_cost_usd,
        )

        # Enforce unknown pricing rejection unless explicitly authorized + conservative rate set
        rates = get_model_pricing_rates(model_name)
        if rates is None:
            raise UnknownPricingError(
                f"Model '{model_name}' has unknown pricing and paid inference is blocked."
            )
        if not quota.get("allow_unpriced_models") and rates is None:
            raise UnknownPricingError(f"Workspace disallows unpriced model '{model_name}'.")

        est_tokens, est_cost = compute_conservative_reservation(
            model_name, len(str(request.get("question") or "")) + 2000
        )

        res = self._adapter.reserve_ai_budget(
            workspace_id=workspace_id,
            request_id=request_id,
            provider=primary_provider.provider_name,
            model=model_name,
            est_tokens=est_tokens,
            est_cost_usd=est_cost,
            global_max_calls=self._settings.max_api_calls,
            global_max_tokens=self._settings.max_total_tokens,
            global_max_cost_usd=self._settings.max_cost_usd,
        )
        res_id = res["reservation_id"]
        safe_ctx = sanitize_context_for_llm(ctx)

        providers_to_try = [primary_provider]
        if fallback_provider is not None and fallback_provider.is_configured():
            providers_to_try.append(fallback_provider)

        last_exc: Exception | None = None
        for idx, prov in enumerate(providers_to_try):
            pid = prov.provider_name
            try:
                self._check_circuit(pid)
            except CircuitOpenError as cb_exc:
                last_exc = cb_exc
                continue

            for attempt in range(self._max_retries + 1):
                if cancel_event is not None and cancel_event.is_set():
                    self._adapter.settle_ai_reservation(
                        reservation_id=res_id, actual_tokens=None, actual_cost_usd=None, status="released"
                    )
                    raise RuntimeError("AI request cancelled.")
                try:
                    result = prov.generate_plan(request, safe_ctx)
                    self._record_success(pid)
                    usages = (result.get("ai_usage") or {}).get("usages") or []
                    tot_tokens = sum(int(u.get("total_tokens") or 0) for u in usages) if usages else None
                    costs = [u.get("estimated_cost_usd") for u in usages if u.get("estimated_cost_usd") is not None]
                    tot_cost = round(sum(float(c) for c in costs), 8) if (usages and len(costs) == len(usages)) else None
                    self._adapter.settle_ai_reservation(
                        reservation_id=res_id,
                        actual_tokens=tot_tokens,
                        actual_cost_usd=tot_cost,
                        status="settled" if tot_cost is not None else "failed_unknown",
                    )
                    if idx > 0:
                        result["used_fallback"] = True
                    return result
                except (BudgetLimitReached, FatalApiError, UnknownPricingError) as fatal:
                    self._record_failure(pid)
                    self._adapter.settle_ai_reservation(
                        reservation_id=res_id, actual_tokens=None, actual_cost_usd=None, status="failed_unknown"
                    )
                    raise type(fatal)(redact_secrets(str(fatal))) from fatal
                except Exception as exc:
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

        self._adapter.settle_ai_reservation(
            reservation_id=res_id, actual_tokens=None, actual_cost_usd=None, status="failed_unknown"
        )
        raise RuntimeError(f"All AI providers failed: {redact_secrets(str(last_exc))}")
