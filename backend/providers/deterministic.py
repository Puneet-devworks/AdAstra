"""Deterministic zero-API-key optimization provider."""

from __future__ import annotations

from typing import Any

from backend.engine.constraints import asks_for_proposed_test, validate_plan
from backend.engine.creative_auth import evaluate_creative_authorization
from backend.engine.evidence_enrichment import enrich_evidence_refs
from backend.engine.feasibility import evaluate_bounded_uncertainty, evaluate_experiment_feasibility
from backend.engine.optimizer import extract_economic_terms_from_text, optimize_allocation
from backend.providers.base import AIProvider


class DeterministicProvider(AIProvider):
    """Pure deterministic engine provider requiring zero external APIs or credentials."""

    @property
    def provider_name(self) -> str:
        return "deterministic"

    def is_configured(self) -> bool:
        return True

    def generate_plan(
        self,
        request: dict[str, Any],
        ctx: dict[str, Any],
    ) -> dict[str, Any]:
        terms = extract_economic_terms_from_text(ctx)
        opt = optimize_allocation(ctx, terms)
        allocations = opt["allocations"]
        unalloc = opt["unallocated_budget_usd"]
        candidates = opt["candidates"]

        creative_auth = evaluate_creative_authorization(ctx)
        bounded_unc = evaluate_bounded_uncertainty(ctx)
        exp_feas = evaluate_experiment_feasibility(ctx)

        creative_recs: list[dict[str, Any]] = []
        for (aid, sid), res in sorted(creative_auth.get("pair_results", {}).items()):
            status_val = res.get("status", "verified")
            reasons = res.get("reasons", [])
            creative_recs.append({
                "ad_variant_id": aid,
                "scope_id": sid,
                "status": status_val,
                "element": "creative_asset",
                "proposed_change": (
                    f"Exclude {aid} in {sid}: {'; '.join(reasons)}"
                    if status_val == "prohibited" and reasons
                    else f"Keep {aid} in {sid} authorized for delivery"
                ),
                "reasons": reasons,
            })

        comparisons: list[dict[str, Any]] = []
        for comp_id, comp in sorted(ctx.get("reconstructed_ab_tests", {}).items()):
            arm_summary = "; ".join(
                f"{a['arm_id']}: spend=${a['pooled_spend_usd']}, outcomes={a['pooled_outcomes']}"
                for a in comp.get("arms", [])
            )
            comparisons.append({
                "comparison_id": comp_id,
                "status": "analyzed",
                "finding": f"Completed A/B comparison {comp_id} ({arm_summary}).",
                "arms": [a["arm_id"] for a in comp.get("arms", [])],
            })

        if asks_for_proposed_test(request.get("question", "")):
            comparisons.append({
                "comparison_id": None,
                "status": "proposed",
                "decision_rule": "Evaluate randomized arms under cutoff and secondary metric limits.",
                "feasible": bool(exp_feas.get("has_signed_test_terms")),
                "reason": "Evaluated against cutoff and signed test window constraints.",
            })

        evidence_refs = enrich_evidence_refs([], ctx)

        feasible_cands = [c for c in candidates if c["is_feasible"]]
        decision_metrics = {
            "objective": request["objective"],
            "budget_usd": float(request["budget_usd"]),
            "allocated_usd": round(float(request["budget_usd"]) - float(unalloc), 2),
            "unallocated_budget_usd": unalloc,
            "feasible_candidates_count": len(feasible_cands),
            "total_candidates_count": len(candidates),
            "bounded_uncertainty_applied": bool(bounded_unc.get("has_bounded_uncertainty")),
        }

        if allocations:
            top = allocations[0]
            rationale = (
                f"Deterministic optimization under '{request['objective']}' allocated "
                f"${decision_metrics['allocated_usd']} across {len(allocations)} placement(s) "
                f"(leading: {top['ad_variant_id']} in {top['scope']['scope_id']})."
            )
        else:
            rationale = (
                f"Deterministic optimization under '{request['objective']}' left full budget "
                f"${request['budget_usd']} unallocated because no candidate satisfied all constraints."
            )

        plan = {
            "allocations": allocations,
            "unallocated_budget_usd": unalloc,
            "decision_metrics": decision_metrics,
            "creative_recommendations": creative_recs,
            "comparisons": comparisons,
            "evidence_refs": evidence_refs,
            "rationale": rationale,
        }

        metrics_for_validation: list[dict[str, Any]] = []
        for pair in ctx.get("aggregated_pairs", []):
            aid = pair["ad_id"]
            sid = pair["scope_id"]
            sec_copy = dict(pair["computed_secondary"])
            sec_copy.setdefault("unit", "%")
            sec_copy.setdefault("limit", sec_copy.get("limit_pct"))
            sec_copy.setdefault("value", sec_copy.get("value_pct"))
            metrics_for_validation.append({
                "ad_variant_id": aid,
                "scope": {"scope_id": sid},
                "primary": dict(pair["computed_primary"]),
                "secondary": sec_copy,
            })

        errors, warnings = validate_plan(
            allocations,
            unalloc,
            metrics_for_validation,
            comparisons,
            evidence_refs,
            rationale,
            ctx,
            creative_recommendations=creative_recs,
        )
        validation = {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
        }
        has_fixture_obs = bool(ctx.get("media_observations_by_sha"))
        source_type = "fixture_observation" if has_fixture_obs else "deterministic"

        return {
            "plan": plan,
            "validation": validation,
            "candidates": candidates,
            "shared_caps": opt.get("shared_caps", []),
            "bounded_uncertainty": bounded_unc,
            "experiment_feasibility": exp_feas,
            "execution_mode": "deterministic",
            "source_type": source_type,
            "ai_usage": None,
        }
