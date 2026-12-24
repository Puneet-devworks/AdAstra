"""Thread-safe API usage governor, exception classification, and conservative reservations."""

from __future__ import annotations

import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.providers.llm_client import (
    KNOWN_MODEL_PRICING_PER_1M,
    UnknownPricingError,
    estimate_model_cost_usd,
    get_model_pricing_rates,
)


class BudgetLimitReached(RuntimeError):
    """Raised when a configured API call, token, or USD budget cap is reached."""


class FatalApiError(RuntimeError):
    """Raised on permanent auth, quota, billing, or config errors to halt all workers."""


class TransientApiError(RuntimeError):
    """Raised on retryable network, timeout, 408, temporary 429, or 5xx errors."""

    def __init__(self, message: str, category: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.category = category
        self.retry_after_s = retry_after_s


class SchemaParseError(ValueError):
    """Raised when an API call succeeded but response JSON failed schema validation."""


def parse_retry_after_seconds(exc: Exception) -> float | None:
    """Extract Retry-After delay in seconds from exception text or headers if present."""
    resp = getattr(exc, "response", None)
    if resp is not None:
        headers = getattr(resp, "headers", None) or {}
        ra = headers.get("Retry-After") or headers.get("retry-after")
        if ra is not None:
            try:
                return max(0.0, float(ra))
            except ValueError:
                pass
    msg = str(exc)
    m = re.search(r"retry[-_\s]?after[:=\s]+(\d+(?:\.\d+)?)\s*s?", msg, re.IGNORECASE)
    if m:
        return max(0.0, float(m.group(1)))
    m2 = re.search(r"retry\s+in\s+(\d+(?:\.\d+)?)\s*s", msg, re.IGNORECASE)
    if m2:
        return max(0.0, float(m2.group(1)))
    return None


FATAL_ERROR_CATEGORIES = frozenset({
    "auth_401",
    "billing_402",
    "daily_quota",
    "permission_403",
    "config_error",
})


def classify_exception(exc: Exception) -> tuple[str, bool, float | None]:
    """Classify an exception into (category, is_retryable, retry_after_s).

    Permanent auth/billing/daily-quota/invalid-request/config errors -> non-retryable.
    Local filesystem errors & deterministic programming/validation errors -> non-retryable.
    SchemaParseError -> non-retryable at transport layer (routed to schema repair).
    Network/timeout/408/temp-429/5xx -> retryable.
    """
    if isinstance(exc, BudgetLimitReached):
        return ("budget_limit", False, None)
    if isinstance(exc, FatalApiError):
        return ("fatal_api", False, None)
    if isinstance(exc, SchemaParseError):
        return ("schema_parse", False, None)
    if isinstance(exc, (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError)):
        return ("filesystem_error", False, None)
    if isinstance(exc, (TypeError, KeyError, AttributeError, AssertionError, ZeroDivisionError)):
        return ("programming_error", False, None)

    msg = str(exc)
    low = msg.lower()
    retry_after = parse_retry_after_seconds(exc)

    # Permanent errors: never retry
    if "401" in msg or "unauthenticated" in low or "api key not valid" in low:
        return ("auth_401", False, None)
    if "402" in msg or "prepayment credits are depleted" in low or "billing" in low:
        return ("billing_402", False, None)
    if "403" in msg or "permission_denied" in low:
        return ("permission_403", False, None)
    if "generaterequestsperday" in low or "free_tier" in low or "daily limit" in low:
        return ("daily_quota", False, None)
    if "400" in msg or "invalid_argument" in low or "not_found" in low or "404" in msg:
        return ("invalid_request_or_model", False, None)
    if "missing gemini_api_key" in low or "configuration" in low:
        return ("config_error", False, None)

    # Retryable transient errors
    if isinstance(exc, TimeoutError) or "timeout" in low or "timed out" in low or "408" in msg:
        return ("timeout_408", True, retry_after)
    if "429" in msg or "rate limit" in low or "too many requests" in low or "resource_exhausted" in low:
        return ("rate_limit_429", True, retry_after)
    if any(code in msg for code in ("500", "502", "503", "504")) or "internal" in low or "unavailable" in low:
        return ("server_5xx", True, retry_after)
    if isinstance(exc, ConnectionError) or "connection" in low or "network" in low or "reset by peer" in low:
        return ("transient_network", True, retry_after)

    return ("unknown_non_retryable", False, None)


DEFAULT_MODEL_RATES = KNOWN_MODEL_PRICING_PER_1M


def get_model_rates(model_name: str) -> tuple[float, float] | None:
    """Return (input_usd_per_1m, output_usd_per_1m) using unified pricing or explicit conservative rate."""
    return get_model_pricing_rates(model_name)


def estimate_usage_cost(usage: dict[str, Any]) -> float | None:
    p = usage.get("prompt_tokens")
    o = usage.get("output_tokens") if usage.get("output_tokens") is not None else usage.get("candidates_tokens")
    t = usage.get("thinking_tokens") or usage.get("thoughts_tokens") or 0
    if p is None or o is None:
        return None
    m = usage.get("model") or ""
    cost, known = estimate_model_cost_usd(m, int(p), int(o) + int(t))
    return cost if known else None


def compute_conservative_reservation(
    model_name: str,
    payload_chars: int,
    media_sizes_bytes: list[int] | None = None,
    max_output_tokens: int = 4096,
    thinking_budget: int = 1024,
) -> tuple[int, float]:
    """Compute conservative (est_tokens, est_cost_usd). Blocks paid dispatch if pricing is unknown."""
    rates = get_model_rates(model_name)
    if rates is None:
        raise UnknownPricingError(
            f"Unknown pricing for model '{model_name}'. Configure ADASTRA_UNKNOWN_MODEL_INPUT_RATE and "
            "ADASTRA_UNKNOWN_MODEL_OUTPUT_RATE to allow conservative reservation."
        )
    est_in = max(1000, (payload_chars // 3) + 400)
    for sz in media_sizes_bytes or []:
        est_in += max(2000, min(25000, sz // 150))
    est_out_plus_think = max_output_tokens + thinking_budget
    est_total = est_in + est_out_plus_think

    in_rate, out_rate = rates
    est_cost = (est_in / 1_000_000.0) * in_rate + (est_out_plus_think / 1_000_000.0) * out_rate
    return est_total, round(max(0.0005, est_cost), 6)


@dataclass
class Reservation:
    calls: int
    est_tokens: int
    est_cost_usd: float
    reservation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    reconciled: bool = False


class UsageGovernor:
    """Centralized thread-safe governor shared by all planning, media, fallback, retry, repair, and judge calls."""

    def __init__(
        self,
        max_api_calls: int | None = None,
        max_total_tokens: int | None = None,
        max_cost_usd: float | None = None,
        prior_calls: int = 0,
        prior_tokens: int = 0,
        prior_cost_usd: float = 0.0,
        prior_unknown_tokens: int = 0,
        prior_unknown_cost_usd: float = 0.0,
    ) -> None:
        self.max_api_calls = max_api_calls
        self.max_total_tokens = max_total_tokens
        self.max_cost_usd = max_cost_usd
        self._lock = threading.Lock()
        self.stop_event = threading.Event()
        self.stop_reason: str | None = None
        self._budget_exhausted = False

        # Prior cumulative lineage expenditure (from resumed ledger)
        self.prior_calls = int(prior_calls)
        self.prior_tokens = int(prior_tokens)
        self.prior_cost_usd = float(prior_cost_usd)
        self.prior_unknown_tokens = int(prior_unknown_tokens)
        self.prior_unknown_cost_usd = float(prior_unknown_cost_usd)

        # Current session counters
        self.calls_completed = 0
        self.calls_failed = 0
        self.calls_unknown_usage = 0
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.thinking_tokens = 0
        self.cached_tokens = 0
        self.total_tokens = 0
        self.cost_usd = 0.0

        self.unknown_reserved_tokens = 0
        self.unknown_reserved_cost_usd = 0.0

        self._active_reservations: dict[str, Reservation] = {}

    def signal_fatal(self, reason: str) -> None:
        with self._lock:
            if self.stop_reason is None:
                self.stop_reason = reason
            self.stop_event.set()

    def is_stopped(self) -> bool:
        return self.stop_event.is_set()

    def _reserved_totals_locked(self) -> tuple[int, int, float]:
        r_calls = sum(r.calls for r in self._active_reservations.values())
        r_tok = sum(r.est_tokens for r in self._active_reservations.values())
        r_cost = sum(r.est_cost_usd for r in self._active_reservations.values())
        return r_calls, r_tok, r_cost

    def reserve(
        self, est_tokens: int = 12000, est_cost_usd: float = 0.01, *, model: str | None = None
    ) -> Reservation:
        """Reserve conservative estimated usage before scheduling an API call."""
        with self._lock:
            if self.stop_event.is_set():
                if self._budget_exhausted:
                    raise BudgetLimitReached(self.stop_reason or "Budget limit reached")
                raise FatalApiError(self.stop_reason or "Execution stopped")

            r_calls, r_tok, r_cost = self._reserved_totals_locked()
            cum_calls = self.prior_calls + self.calls_completed + r_calls + 1
            if self.max_api_calls is not None and cum_calls > self.max_api_calls:
                self.stop_reason = f"max_api_calls ({self.max_api_calls}) reached"
                self._budget_exhausted = True
                self.stop_event.set()
                raise BudgetLimitReached(self.stop_reason)

            effective_tokens = (
                self.prior_tokens
                + self.prior_unknown_tokens
                + self.total_tokens
                + self.unknown_reserved_tokens
                + r_tok
                + est_tokens
            )
            if self.max_total_tokens is not None and effective_tokens > self.max_total_tokens:
                self.stop_reason = f"max_total_tokens ({self.max_total_tokens}) reached"
                self._budget_exhausted = True
                self.stop_event.set()
                raise BudgetLimitReached(self.stop_reason)

            effective_cost = (
                self.prior_cost_usd
                + self.prior_unknown_cost_usd
                + self.cost_usd
                + self.unknown_reserved_cost_usd
                + r_cost
                + est_cost_usd
            )
            if self.max_cost_usd is not None and effective_cost > self.max_cost_usd + 1e-9:
                self.stop_reason = f"max_cost_usd (${self.max_cost_usd:.4f}) reached"
                self._budget_exhausted = True
                self.stop_event.set()
                raise BudgetLimitReached(self.stop_reason)

            res = Reservation(calls=1, est_tokens=est_tokens, est_cost_usd=est_cost_usd)
            self._active_reservations[res.reservation_id] = res
            return res

    def reconcile(
        self,
        res: Reservation,
        actual_usage: dict[str, Any] | None,
        actual_cost_usd: float | None = None,
        failed: bool = False,
    ) -> None:
        """Idempotently release only this reservation's ID and record actual usage."""
        with self._lock:
            if res.reconciled or res.reservation_id not in self._active_reservations:
                return
            res.reconciled = True
            self._active_reservations.pop(res.reservation_id, None)

            self.calls_completed += 1
            if failed:
                self.calls_failed += 1
            if actual_usage is None or actual_usage.get("total_tokens") is None:
                self.calls_unknown_usage += 1
                self.unknown_reserved_tokens += res.est_tokens
                self.unknown_reserved_cost_usd += res.est_cost_usd
            else:
                self.prompt_tokens += int(actual_usage.get("prompt_tokens") or 0)
                self.output_tokens += int(actual_usage.get("output_tokens") or actual_usage.get("candidates_tokens") or 0)
                self.thinking_tokens += int(actual_usage.get("thinking_tokens") or actual_usage.get("thoughts_tokens") or 0)
                self.cached_tokens += int(actual_usage.get("cached_tokens") or 0)
                self.total_tokens += int(actual_usage.get("total_tokens") or 0)
                if actual_cost_usd is not None:
                    self.cost_usd += float(actual_cost_usd)
                else:
                    # Retain monetary liability when cost is unknown even if tokens are known
                    self.unknown_reserved_cost_usd += res.est_cost_usd

            # Stop new dispatch immediately if actual+unknown cumulative usage exceeds configured limits
            cum_tok = self.prior_tokens + self.prior_unknown_tokens + self.total_tokens + self.unknown_reserved_tokens
            cum_cost = self.prior_cost_usd + self.prior_unknown_cost_usd + self.cost_usd + self.unknown_reserved_cost_usd
            if self.max_total_tokens is not None and cum_tok >= self.max_total_tokens:
                self.stop_reason = f"actual+unknown tokens reached max_total_tokens ({self.max_total_tokens})"
                self._budget_exhausted = True
                self.stop_event.set()
            if self.max_cost_usd is not None and cum_cost >= self.max_cost_usd - 1e-9:
                self.stop_reason = f"actual+unknown cost reached max_cost_usd (${self.max_cost_usd:.4f})"
                self._budget_exhausted = True
                self.stop_event.set()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            r_calls, r_tok, r_cost = self._reserved_totals_locked()
            return {
                "prior_calls": self.prior_calls,
                "prior_tokens": self.prior_tokens,
                "prior_cost_usd": round(self.prior_cost_usd, 6),
                "prior_unknown_tokens": self.prior_unknown_tokens,
                "prior_unknown_cost_usd": round(self.prior_unknown_cost_usd, 6),
                "calls_completed": self.calls_completed,
                "calls_failed": self.calls_failed,
                "calls_unknown_usage": self.calls_unknown_usage,
                "active_reserved_calls": r_calls,
                "active_reserved_tokens": r_tok,
                "active_reserved_cost_usd": round(r_cost, 6),
                "prompt_tokens": self.prompt_tokens,
                "output_tokens": self.output_tokens,
                "thinking_tokens": self.thinking_tokens,
                "cached_tokens": self.cached_tokens,
                "total_tokens": self.total_tokens,
                "cost_usd": round(self.cost_usd, 6),
                "unknown_reserved_tokens": self.unknown_reserved_tokens,
                "unknown_reserved_cost_usd": round(self.unknown_reserved_cost_usd, 6),
                "cumulative_calls": self.prior_calls + self.calls_completed,
                "cumulative_tokens": self.prior_tokens + self.total_tokens,
                "cumulative_cost_usd": round(self.prior_cost_usd + self.cost_usd, 6),
                "stopped": self.stop_event.is_set(),
                "stop_reason": self.stop_reason,
            }
