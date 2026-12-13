"""Campaign intelligence, dashboard, creatives, experiments, and guardrails service."""

from __future__ import annotations

from typing import Any

from backend.adapters.base import StorageAdapter
from backend.engine.creative_auth import evaluate_creative_authorization
from backend.engine.feasibility import evaluate_experiment_feasibility
from backend.models.domain import (
    ABComparison,
    Campaign,
    CreativeObservation,
    GuardrailConfig,
)
from backend.models.schemas import (
    CampaignDetailResponse,
    CreativeListResponse,
    DashboardSummaryResponse,
    ExperimentFeasibilityRequest,
)


class CampaignService:
    """Provides domain queries and engine-backed feasibility/eligibility evaluations."""

    def __init__(self, adapter: StorageAdapter) -> None:
        self._adapter = adapter

    def get_dashboard_summary(self) -> DashboardSummaryResponse:
        campaigns = self._adapter.list_campaigns()
        ads = self._adapter.list_ads()
        scopes = self._adapter.list_scopes()
        decisions = self._adapter.list_decisions(limit=100)
        deliveries = self._adapter.list_deliveries()

        total_spend = round(sum(float(d.get("spend_usd", 0.0)) for d in deliveries), 2)

        # Compute confirmed outcomes across campaigns using context builder
        total_outcomes = 0
        trends: list[dict[str, Any]] = []
        for camp in campaigns:
            ctx = self._adapter.build_case_context({
                "case_id": f"dash_{camp.campaign_id}",
                "campaign_id": camp.campaign_id,
                "question": "",
                "budget_usd": 100.0,
                "objective": camp.objective,
                "as_of": "2026-10-15",
                "success_event": camp.success_event,
                "secondary_metric": camp.secondary_metric,
                "secondary_operator": camp.secondary_operator,
                "secondary_limit_pct": camp.secondary_limit_pct,
            })
            camp_spend = sum(float(d["spend_usd"]) for d in ctx.get("deliveries", []))
            camp_outcomes = sum(
                int(p["qualifying_outcomes"])
                for p in ctx.get("aggregated_pairs", [])
                if p.get("qualifying_outcomes") is not None
            )
            total_outcomes += camp_outcomes
            trends.append({
                "campaign_id": camp.campaign_id,
                "title": camp.title,
                "objective": camp.objective,
                "spend_usd": round(camp_spend, 2),
                "confirmed_outcomes": camp_outcomes,
                "cost_per_outcome_usd": round(camp_spend / camp_outcomes, 2) if camp_outcomes > 0 else None,
            })

        avg_cpo = round(total_spend / total_outcomes, 2) if total_outcomes > 0 else None

        return DashboardSummaryResponse(
            total_campaigns=len(campaigns),
            total_ads=len(ads),
            total_scopes=len(scopes),
            total_decisions=len(decisions),
            total_historical_spend_usd=total_spend,
            total_confirmed_outcomes=total_outcomes,
            avg_cost_per_outcome_usd=avg_cpo,
            performance_trends=trends,
            scenario_coverage=[
                "cost_per_outcome",
                "max_confirmed_outcomes",
                "net_value",
                "negative_net_value_filtering",
                "shared_spend_caps",
                "indivisible_bookings",
                "missing_evidence",
                "pending_secondary_reports",
                "bounded_uncertainty",
                "creative_restrictions",
                "ab_experiment_feasibility",
            ],
        )

    def get_campaign_detail(self, campaign_id: str) -> CampaignDetailResponse | None:
        camp = self._adapter.get_campaign(campaign_id)
        if camp is None:
            return None
        return CampaignDetailResponse(
            campaign=camp,
            scopes=self._adapter.list_scopes(campaign_id),
            ads=self._adapter.list_ads(campaign_id),
            deliveries=self._adapter.list_deliveries(campaign_id),
        )

    def get_creatives_and_eligibility(self, ad_id: str | None = None) -> CreativeListResponse:
        observations = self._adapter.list_creative_observations(ad_id=ad_id)
        eligibility: list[dict[str, Any]] = []
        for camp in self._adapter.list_campaigns():
            ctx = self._adapter.build_case_context({
                "case_id": f"cre_{camp.campaign_id}",
                "campaign_id": camp.campaign_id,
                "question": "",
                "budget_usd": 100.0,
                "objective": camp.objective,
                "as_of": "2026-10-15",
                "success_event": camp.success_event,
                "secondary_metric": camp.secondary_metric,
                "secondary_operator": camp.secondary_operator,
                "secondary_limit_pct": camp.secondary_limit_pct,
            })
            auth = evaluate_creative_authorization(ctx)
            for (aid, sid), res in sorted(auth.get("pair_results", {}).items()):
                if ad_id is not None and aid != ad_id:
                    continue
                eligibility.append({
                    "campaign_id": camp.campaign_id,
                    "ad_id": aid,
                    "scope_id": sid,
                    "status": res.get("status", "verified"),
                    "reasons": res.get("reasons", []),
                })
        return CreativeListResponse(observations=observations, eligibility_summary=eligibility)

    def list_experiments(self, campaign_id: str | None = None) -> list[ABComparison]:
        return self._adapter.list_ab_comparisons(campaign_id=campaign_id)

    def check_experiment_feasibility(self, req: ExperimentFeasibilityRequest) -> dict[str, Any]:
        camp = self._adapter.get_campaign(req.campaign_id)
        if camp is None:
            raise KeyError(f"Campaign '{req.campaign_id}' not found.")
        ctx = self._adapter.build_case_context({
            "case_id": f"exp_{req.campaign_id}",
            "campaign_id": req.campaign_id,
            "question": req.question,
            "budget_usd": 100.0,
            "objective": camp.objective,
            "as_of": req.as_of,
            "success_event": camp.success_event,
            "secondary_metric": camp.secondary_metric,
            "secondary_operator": camp.secondary_operator,
            "secondary_limit_pct": camp.secondary_limit_pct,
        })
        return evaluate_experiment_feasibility(ctx)

    def list_guardrails(self) -> list[GuardrailConfig]:
        return self._adapter.list_guardrails()

    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> GuardrailConfig | None:
        return self._adapter.update_guardrail(guardrail_id, enabled=enabled, parameters=parameters)
