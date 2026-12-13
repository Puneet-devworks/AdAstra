"""Optional live Gemini AI provider using server-side credentials."""

from __future__ import annotations

from typing import Any

from backend.engine.constraints import validate_plan
from backend.engine.feasibility import evaluate_bounded_uncertainty, evaluate_experiment_feasibility
from backend.engine.governor import UsageGovernor
from backend.engine.ledger import ApiAttemptLedger
from backend.engine.optimizer import extract_economic_terms_from_text, optimize_allocation
from backend.providers.base import AIProvider


class GeminiProvider(AIProvider):
    """Live Gemini inference provider with UsageGovernor and ApiAttemptLedger.

    Never fabricates usage or live AI responses; requires a valid server-side GEMINI_API_KEY.
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        model_name: str = "gemini-2.5-flash",
        fallback_model: str | None = "gemini-2.5-pro",
        max_api_calls: int = 25,
        max_total_tokens: int = 120_000,
        max_cost_usd: float = 0.50,
    ) -> None:
        self._api_key = (api_key or "").strip() or None
        self._model_name = model_name
        self._fallback_model = fallback_model
        self._governor = UsageGovernor(
            max_api_calls=max_api_calls,
            max_total_tokens=max_total_tokens,
            max_cost_usd=max_cost_usd,
        )

    @property
    def provider_name(self) -> str:
        return "gemini"

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def generate_plan(
        self,
        request: dict[str, Any],
        ctx: dict[str, Any],
    ) -> dict[str, Any]:
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured on the server.")

        from google import genai
        from backend.engine.agent import run_case

        client = genai.Client(api_key=self._api_key)
        ledger = ApiAttemptLedger()
        trace = run_case(
            request=request,
            client=client,
            model_name=self._model_name,
            fallback_model=self._fallback_model,
            governor=self._governor,
            ledger=ledger,
            save_trace=False,
            ctx=ctx,
        )
        plan = trace.get("final_plan") or {}
        errors, warnings = validate_plan(
            plan.get("allocations", []),
            plan.get("unallocated_budget_usd", 0.0),
            plan.get("decision_metrics", []) if isinstance(plan.get("decision_metrics"), list) else [],
            plan.get("comparisons", []),
            plan.get("evidence_refs", []),
            str(plan.get("rationale", "")),
            ctx,
            creative_recommendations=plan.get("creative_recommendations", []),
        )
        validation = {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}
        terms = extract_economic_terms_from_text(ctx)
        opt = optimize_allocation(ctx, terms)

        return {
            "plan": plan,
            "validation": validation,
            "candidates": opt.get("candidates", []),
            "shared_caps": opt.get("shared_caps", []),
            "bounded_uncertainty": evaluate_bounded_uncertainty(ctx),
            "experiment_feasibility": evaluate_experiment_feasibility(ctx),
            "execution_mode": "live_ai",
            "source_type": "live_gemini",
            "ai_usage": {
                "model": self._model_name,
                "usage_summary": trace.get("usage", {}),
                "ledger_entries": ledger.entries if hasattr(ledger, "entries") else [],
            },
        }
