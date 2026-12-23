"""Campaign intelligence, dashboard, creatives, experiments, and guardrails service."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.engine.creative_auth import evaluate_creative_authorization
from backend.engine.feasibility import evaluate_experiment_feasibility
from backend.models.domain import ABComparison, DEMO_WORKSPACE_ID, GuardrailConfig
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

    def get_dashboard_summary(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        as_of: str = "2026-10-15",
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> DashboardSummaryResponse:
        campaigns = self._adapter.list_campaigns(workspace_id=workspace_id)
        ads = self._adapter.list_ads(workspace_id=workspace_id)
        scopes = self._adapter.list_scopes(workspace_id=workspace_id)
        decisions = self._adapter.list_decisions(limit=100, workspace_id=workspace_id)
        demo_reqs = {r["campaign_id"]: r for r in self._adapter.list_demo_requests(workspace_id=workspace_id)}

        total_spend = 0.0
        total_outcomes = 0
        total_net_value = 0.0
        has_net_value = False
        trends: list[dict[str, Any]] = []
        daily_buckets: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"date": "", "spend_usd": 0.0, "confirmed_outcomes": 0}
        )

        for camp in campaigns:
            req_meta = demo_reqs.get(camp.campaign_id, {})
            outcome_val = req_meta.get("outcome_value_usd")
            incentive_val = float(req_meta.get("incentive_cost_usd") or 0.0)
            ctx = self._adapter.build_case_context({
                "case_id": f"dash_{camp.campaign_id}",
                "campaign_id": camp.campaign_id,
                "question": "",
                "budget_usd": float(req_meta.get("budget_usd") or 100.0),
                "objective": camp.objective,
                "as_of": as_of,
                "success_event": camp.success_event,
                "secondary_metric": camp.secondary_metric,
                "secondary_operator": camp.secondary_operator,
                "secondary_limit_pct": camp.secondary_limit_pct,
                "outcome_value_usd": outcome_val,
                "incentive_cost_usd": incentive_val,
            }, workspace_id=workspace_id)

            camp_dels = [
                d
                for d in ctx.get("deliveries", [])
                if (not start_date or d["delivery_date"] >= start_date)
                and (not end_date or d["delivery_date"] <= end_date)
            ]
            camp_spend = sum(float(d["spend_usd"]) for d in camp_dels)
            camp_outcomes = sum(
                int(d["qualifying_outcomes"])
                for d in camp_dels
                if d.get("qualifying_outcomes") is not None
            )
            for d in camp_dels:
                dt_str = d["delivery_date"]
                daily_buckets[dt_str]["date"] = dt_str
                daily_buckets[dt_str]["spend_usd"] = round(
                    daily_buckets[dt_str]["spend_usd"] + float(d["spend_usd"]), 2
                )
                if d.get("qualifying_outcomes") is not None:
                    daily_buckets[dt_str]["confirmed_outcomes"] += int(d["qualifying_outcomes"])

            camp_net_value: float | None = None
            if outcome_val is not None and camp_spend > 0:
                camp_net_value = round(camp_outcomes * (float(outcome_val) - incentive_val) - camp_spend, 2)
                total_net_value += camp_net_value
                has_net_value = True

            total_spend += camp_spend
            total_outcomes += camp_outcomes
            trends.append({
                "campaign_id": camp.campaign_id,
                "title": camp.title,
                "objective": camp.objective,
                "spend_usd": round(camp_spend, 2),
                "confirmed_outcomes": camp_outcomes,
                "cost_per_outcome_usd": round(camp_spend / camp_outcomes, 2) if camp_outcomes > 0 else None,
                "net_value_usd": camp_net_value,
            })

        total_spend = round(total_spend, 2)
        avg_cpo = round(total_spend / total_outcomes, 2) if total_outcomes > 0 else None
        time_series = [daily_buckets[k] for k in sorted(daily_buckets.keys())]

        return DashboardSummaryResponse(
            total_campaigns=len(campaigns),
            total_ads=len(ads),
            total_scopes=len(scopes),
            total_decisions=len(decisions),
            total_historical_spend_usd=total_spend,
            total_confirmed_outcomes=total_outcomes,
            avg_cost_per_outcome_usd=avg_cpo,
            performance_trends=[
                *trends,
                {
                    "summary_meta": True,
                    "as_of": as_of,
                    "start_date": start_date,
                    "end_date": end_date,
                    "total_net_value_usd": round(total_net_value, 2) if has_net_value else None,
                    "time_series": time_series,
                },
            ],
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

    def get_campaign_detail(
        self, campaign_id: str, as_of: str = "2026-10-15", workspace_id: str = DEMO_WORKSPACE_ID
    ) -> CampaignDetailResponse | None:
        camp = self._adapter.get_campaign(campaign_id, workspace_id=workspace_id)
        if camp is None:
            return None
        ctx = self._adapter.build_case_context({
            "case_id": f"detail_{campaign_id}",
            "campaign_id": campaign_id,
            "question": "",
            "budget_usd": 100.0,
            "objective": camp.objective,
            "as_of": as_of,
            "success_event": camp.success_event,
            "secondary_metric": camp.secondary_metric,
            "secondary_operator": camp.secondary_operator,
            "secondary_limit_pct": camp.secondary_limit_pct,
        }, workspace_id=workspace_id)
        return CampaignDetailResponse(
            campaign=camp,
            scopes=self._adapter.list_scopes(campaign_id, workspace_id=workspace_id),
            ads=self._adapter.list_ads(campaign_id, workspace_id=workspace_id),
            deliveries=ctx.get("deliveries", []),
        )

    def get_creatives_and_eligibility(
        self, ad_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> CreativeListResponse:
        observations = self._adapter.list_creative_observations(ad_id=ad_id, workspace_id=workspace_id)
        eligibility: list[dict[str, Any]] = []
        for camp in self._adapter.list_campaigns(workspace_id=workspace_id):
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
            }, workspace_id=workspace_id)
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
                    "served_duration_ms": res.get("served_duration_ms"),
                    "media_format": res.get("media_format"),
                })
        return CreativeListResponse(observations=observations, eligibility_summary=eligibility)

    def list_experiments(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[ABComparison]:
        return self._adapter.list_ab_comparisons(campaign_id=campaign_id, workspace_id=workspace_id)

    def check_experiment_feasibility(
        self, req: ExperimentFeasibilityRequest, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any]:
        camp = self._adapter.get_campaign(req.campaign_id, workspace_id=workspace_id)
        if camp is None:
            raise KeyError(f"Campaign '{req.campaign_id}' not found.")
        ctx = self._adapter.build_case_context({
            "case_id": f"exp_{req.campaign_id}",
            "campaign_id": req.campaign_id,
            "question": req.question,
            "budget_usd": float(req.budget_usd),
            "objective": camp.objective,
            "as_of": req.as_of,
            "success_event": camp.success_event,
            "secondary_metric": camp.secondary_metric,
            "secondary_operator": camp.secondary_operator,
            "secondary_limit_pct": camp.secondary_limit_pct,
        }, workspace_id=workspace_id)
        raw = evaluate_experiment_feasibility(ctx)
        slots = raw.get("slots") or []
        rec = raw.get("recommended_slot")
        est_cost = float(rec.get("estimated_cost_usd")) if rec and rec.get("estimated_cost_usd") is not None else None
        inv_ok = True
        if req.available_inventory_usd is not None and est_cost is not None:
            inv_ok = req.available_inventory_usd >= est_cost
        deadline_ok = True
        if req.deadline_date and rec and rec.get("result_date"):
            deadline_ok = str(rec["result_date"]) <= req.deadline_date
        feasible = bool(
            rec is not None
            and rec.get("fits_budget", True)
            and rec.get("fits_deadline", True)
            and inv_ok
            and deadline_ok
        )
        return {
            "campaign_id": req.campaign_id,
            "as_of": req.as_of,
            "budget_usd": float(req.budget_usd),
            "available_inventory_usd": req.available_inventory_usd,
            "deadline_date": req.deadline_date,
            "has_signed_test_terms": bool(raw.get("has_signed_test_terms")),
            "feasible": feasible,
            "recommended_slot": rec,
            "slots": slots,
            "decision_criteria": {
                "requires_signed_terms": True,
                "requires_budget_fit": True,
                "requires_inventory_fit": req.available_inventory_usd is not None,
                "requires_settlement_before_deadline": True,
            },
        }

    def list_guardrails(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[GuardrailConfig]:
        return self._adapter.list_guardrails(workspace_id=workspace_id)

    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> GuardrailConfig | None:
        return self._adapter.update_guardrail(
            guardrail_id, enabled=enabled, parameters=parameters, workspace_id=workspace_id
        )
