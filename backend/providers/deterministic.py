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
        guardrails: list[Any] | None = None,
    ) -> dict[str, Any]:
        terms = extract_economic_terms_from_text(ctx)
        if guardrails:
            g_map = {getattr(g, "guardrail_id", None): g for g in guardrails}
            g_sec = g_map.get("gr_secondary")
            if g_sec and g_sec.enabled and g_sec.parameters.get("allow_pending_without_bound"):
                terms.allow_pending_secondary = True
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
        allocated_pairs = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocations}
        rejected_candidates: list[dict[str, Any]] = []
        total_proj_outcomes = 0.0
        total_proj_net_value = 0.0
        has_proj_outcomes = False
        has_proj_net_value = False

        for a in allocations:
            aid = a["ad_variant_id"]
            sid = a["scope"]["scope_id"]
            cand = next((c for c in candidates if c["ad_id"] == aid and c["scope_id"] == sid), None)
            if cand:
                amt = float(a["allocation_usd"])
                prop_spend = float(cand.get("proposed_spend_usd") or 0.0)
                scale = (amt / prop_spend) if prop_spend > 0 else 1.0
                if cand.get("projected_outcomes") is not None:
                    has_proj_outcomes = True
                    total_proj_outcomes += float(cand["projected_outcomes"]) * scale
                if cand.get("projected_net_value_usd") is not None:
                    has_proj_net_value = True
                    total_proj_net_value += float(cand["projected_net_value_usd"]) * scale

        for c in candidates:
            if (c["ad_id"], c["scope_id"]) in allocated_pairs:
                continue
            reasons: list[str] = []
            if not c["eligible"]:
                reasons.append("Ineligible delivery scope")
            if c.get("creative_status") == "prohibited":
                reasons.extend(c.get("creative_reasons") or ["Creative restriction violated"])
            if c.get("guardrail_violations"):
                reasons.extend(c["guardrail_violations"])
            if c.get("secondary_status") == "confirmed" and c.get("secondary_meets_limit") is False:
                reasons.append("Secondary metric limit exceeded")
            elif c.get("secondary_status") in ("pending", "unavailable"):
                reasons.append(f"Secondary metric status is {c['secondary_status']}")
            if c.get("qualifying_outcomes") in (None, 0):
                reasons.append("Missing or zero confirmed qualifying outcomes")
            if not reasons and c["is_feasible"]:
                if (
                    request["objective"] == "net_value"
                    and terms.require_positive_net_value
                    and (c.get("projected_net_value_usd") is None or c["projected_net_value_usd"] <= 0)
                ):
                    reasons.append("Negative or non-positive net economic value")
                else:
                    reasons.append("Outranked or constrained by budget/shared spend cap")
            rejected_candidates.append({
                "ad_id": c["ad_id"],
                "scope_id": c["scope_id"],
                "is_feasible": c["is_feasible"],
                "rejection_reasons": reasons,
                "projected_outcomes": c.get("projected_outcomes"),
                "projected_net_value_usd": c.get("projected_net_value_usd"),
            })

        decision_metrics = {
            "objective": request["objective"],
            "budget_usd": float(request["budget_usd"]),
            "allocated_usd": round(float(request["budget_usd"]) - float(unalloc), 2),
            "unallocated_budget_usd": unalloc,
            "projected_outcomes": round(total_proj_outcomes, 2) if has_proj_outcomes else None,
            "projected_net_value_usd": round(total_proj_net_value, 2) if has_proj_net_value else None,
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
            "rejected_candidates": rejected_candidates,
            "projected_outcomes": decision_metrics["projected_outcomes"],
            "projected_net_value_usd": decision_metrics["projected_net_value_usd"],
            "shared_caps": opt.get("shared_caps", []),
            "bounded_uncertainty": bounded_unc,
            "experiment_feasibility": exp_feas,
            "execution_mode": "deterministic",
            "source_type": source_type,
            "provider_used": "deterministic",
            "model_used": "adastra-deterministic-v1",
            "used_fallback": False,
            "ai_usage": None,
        }
