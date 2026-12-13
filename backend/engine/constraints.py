"""Deterministic constraint and grounding validation for campaign budget plans."""

from __future__ import annotations

import math
import re
from typing import Any

from backend.engine.creative_auth import evaluate_creative_authorization, evaluate_multi_guardrails
from backend.engine.feasibility import evaluate_bounded_uncertainty, evaluate_experiment_feasibility
from backend.engine.optimizer import compute_candidate_economics, extract_economic_terms_from_text


def collect_valid_and_post_cutoff_sources(ctx: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return (valid_cutoff_source_ids, post_cutoff_source_ids) for a case context."""
    req = ctx["request"]
    case_id = req["case_id"]
    campaign_id = req["campaign_id"]
    as_of = req["as_of"]

    valid: set[str] = {case_id, campaign_id}
    if ctx.get("campaign_brief", {}).get("file"):
        valid.add(ctx["campaign_brief"]["file"])
        valid.add(f"campaign_briefs/{ctx['campaign_brief']['file']}")

    for s in ctx["scopes"]:
        valid.add(s["scope_id"])
    for a in ctx["ads"]:
        valid.add(a["ad_id"])
        if a.get("media_path"):
            valid.add(a["media_path"])
    for d in ctx["deliveries"] + ctx["peer_deliveries"]:
        valid.add(d["delivery_id"])
        valid.add(d["scope_id"])
        if d.get("ad_limit"):
            valid.add(d["ad_limit"]["limit_id"])
        for o in d.get("outcomes", []):
            valid.add(o["report_id"])
        for sr in d.get("secondary_reports", []):
            valid.add(sr["report_id"])
        for vs in d.get("video_segments", []):
            valid.add(vs["segment_report_id"])
    for comp_id in ctx.get("ab_tests", {}):
        valid.add(comp_id)
        for row in ctx["ab_tests"][comp_id]:
            valid.add(row["arm_id"])
            valid.add(row["delivery_id"])

    for comp in ctx.get("reconstructed_ab_tests", {}).values():
        for arm in comp.get("arms", []):
            for did in arm.get("delivery_ids", []):
                valid.add(did)

    post_cutoff: set[str] = set(ctx.get("post_cutoff_ids") or [])
    query_fn = ctx.get("_query_fn")
    del_ids = [d["delivery_id"] for d in ctx["deliveries"] + ctx["peer_deliveries"]]
    if query_fn is not None and del_ids:
        ph = ",".join("?" * len(del_ids))
        for r in query_fn(
            "outcome_reports.sqlite",
            f"SELECT report_id FROM outcome_reports WHERE delivery_id IN ({ph}) AND reported_on > ?",
            (*del_ids, as_of),
        ):
            post_cutoff.add(r["report_id"])
        for r in query_fn(
            "secondary_reports.sqlite",
            f"SELECT report_id FROM secondary_reports WHERE delivery_id IN ({ph}) AND reported_on > ?",
            (*del_ids, as_of),
        ):
            post_cutoff.add(r["report_id"])
        for r in query_fn(
            "ab_tests.sqlite",
            f"SELECT comparison_id FROM ab_tests WHERE delivery_id IN ({ph}) AND reported_on > ?",
            (*del_ids, as_of),
        ):
            post_cutoff.add(r["comparison_id"])
        for r in query_fn(
            "video_segment_metrics.sqlite",
            f"SELECT segment_report_id FROM video_segment_metrics WHERE delivery_id IN ({ph}) AND reported_on > ?",
            (*del_ids, as_of),
        ):
            post_cutoff.add(r["segment_report_id"])

    scope_ids = [s["scope_id"] for s in ctx["scopes"]]
    if query_fn is not None and scope_ids:
        sph = ",".join("?" * len(scope_ids))
        for r in query_fn(
            "ad_limits.sqlite",
            f"SELECT limit_id FROM ad_limits WHERE scope_id IN ({sph}) AND (reported_on > ? OR effective_on > ?)",
            (*scope_ids, as_of, as_of),
        ):
            post_cutoff.add(r["limit_id"])

    return valid, post_cutoff


def _parse_ts_seconds(ts_str: str) -> list[int]:
    """Extract all MM:SS or HH:MM:SS timestamps in seconds from a reference string."""
    secs: list[int] = []
    for m in re.finditer(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})", ts_str):
        hh = int(m.group(1)) if m.group(1) else 0
        mm = int(m.group(2))
        ss = int(m.group(3))
        if mm >= 60 or ss >= 60:
            secs.append(10**9)  # impossible clock value
        else:
            secs.append(hh * 3600 + mm * 60 + ss)
    return secs


def asks_for_proposed_test(question: str, ctx: dict[str, Any] | None = None) -> bool:
    """Return True only when the request requires a proposed/follow-up experiment.

    Evaluates conditional 'only if ... settled count of zero' clauses against actual outcome state
    when ctx is provided, and distinguishes reviewing an already-tested creative edit.
    """
    q_low = question.lower()
    if re.search(r"\b(?:propose|design|recommend|outline)\b[^.?!]*\bonly if\b", q_low):
        if ctx is not None and ("settled" in q_low and "zero" in q_low):
            named_ads = set(re.findall(r"\bad_\d+\b", q_low))
            has_settled_zero = any(
                p.get("qualifying_outcomes") == 0
                and p.get("outcome_count_status", "confirmed") == "confirmed"
                and (not named_ads or p.get("ad_id") in named_ads)
                for p in ctx.get("aggregated_pairs", [])
            )
            return has_settled_zero
        return False
    if re.search(
        r"\b(?:propose|design|recommend|outline)\s+(?:a|an|one|the\s+next|what)?\s*(?:[\w-]+\s+){0,3}(?:a/b\s+)?test\b",
        q_low,
    ):
        return True
    if any(
        phrase in q_low
        for phrase in (
            "follow-up test",
            "what to test next",
            "opening-shot test",
            "future test",
            "test next",
            "propose what to test",
        )
    ):
        return True
    return False


def _is_meaningful_rationale(rationale: str, ctx: dict[str, Any]) -> bool:
    """Reject empty, ultra-short, or digit-padded nonsense rationales."""
    words = re.findall(r"[A-Za-z]{2,}", rationale)
    if len(words) < 6:
        return False
    low = rationale.lower()
    domain_terms = (
        "budget", "allocat", "unallocat", "cap", "limit", "scope", "order", "download",
        "install", "cost", "value", "return", "uninstall", "pending", "eligible", "ineligible",
        "video", "test", "arm", "rate", "spend", "ad_", "scope_", "deadline", "cutoff",
        "fulfill", "confirm", "campaign", "metric", "capacity", "reserve", "booking",
        "fund", "qualif", "market", "pass", "fail", "review", "outcome", "deliver",
    )
    has_domain = any(t in low for t in domain_terms)
    return has_domain


def validate_plan(
    allocations: list[dict[str, Any]],
    unallocated_budget_usd: float,
    decision_metrics: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    evidence_refs: list[dict[str, Any]],
    rationale: str,
    ctx: dict[str, Any],
    creative_recommendations: list[dict[str, Any]] | None = None,
) -> tuple[list[str], list[str]]:
    """Validate a candidate plan against all deterministic constraints and grounding rules."""
    errors: list[str] = []
    warnings: list[str] = []

    req = ctx["request"]
    q_low = req["question"].lower()
    budget = float(req["budget_usd"])
    scope_map = {s["scope_id"]: s for s in ctx["scopes"]}
    ad_map = {a["ad_id"]: a for a in ctx["ads"]}
    agg_pair_map = ctx.get("aggregated_pair_map", {})
    terms = extract_economic_terms_from_text(ctx)
    cands = compute_candidate_economics(ctx, terms)
    cand_by_pair = {(c["scope_id"], c["ad_id"]): c for c in cands}
    bounded_unc = evaluate_bounded_uncertainty(ctx)
    creative_auth = evaluate_creative_authorization(ctx)["pair_results"]
    multi_guardrails = evaluate_multi_guardrails(ctx)
    exp_feas = evaluate_experiment_feasibility(ctx, available_budget_usd=unallocated_budget_usd if math.isfinite(unallocated_budget_usd) else None)
    ads_by_id = {str(a.get("ad_id") or ""): a for a in ctx.get("ads", [])}

    if not math.isfinite(unallocated_budget_usd) or unallocated_budget_usd < -1e-6:
        errors.append(f"unallocated_budget_usd must be finite and non-negative, got {unallocated_budget_usd}")

    cum_scope_spend: dict[str, float] = {}
    cum_pair_spend: dict[tuple[str, str], float] = {}
    total_alloc = 0.0

    for idx, a in enumerate(allocations):
        if not isinstance(a, dict):
            errors.append(f"Allocation[{idx}] must be an object")
            continue
        aid = a.get("ad_variant_id")
        sid = (a.get("scope") or {}).get("scope_id") if isinstance(a.get("scope"), dict) else None
        amt_raw = a.get("allocation_usd")

        if amt_raw is None or isinstance(amt_raw, bool) or not isinstance(amt_raw, (int, float)) or not math.isfinite(float(amt_raw)):
            errors.append(f"Allocation[{idx}] has non-finite allocation_usd: {amt_raw}")
            continue
        amt = float(amt_raw)
        if amt <= 0:
            errors.append(f"Allocation[{idx}] must have positive allocation_usd, got {amt}")
            continue

        total_alloc += amt

        ad = ad_map.get(aid)
        if not ad:
            errors.append(f"Allocation[{idx}] references unknown ad_variant_id '{aid}'")
        elif ad.get("ad_source") == "peer":
            errors.append(f"Allocation[{idx}] funds peer ad '{aid}'")

        scope = scope_map.get(sid)
        if not scope:
            errors.append(f"Allocation[{idx}] references unknown scope_id '{sid}'")
            continue
        if scope.get("eligible") != 1:
            errors.append(f"Allocation[{idx}] funds ineligible scope '{sid}' (eligible={scope.get('eligible')})")

        pair = agg_pair_map.get((sid, aid))
        if pair is None:
            errors.append(f"Allocation[{idx}] ({aid}, {sid}) has no cutoff-valid delivery record in this case")
        else:
            if pair.get("remaining_capacity") == 0:
                errors.append(f"Allocation[{idx}] ({aid}, {sid}) has remaining_capacity=0")
            # P0-1: Reject zero-outcome and unsupported primary outcome funding
            cand = cand_by_pair.get((sid, aid), {})
            if pair.get("qualifying_outcomes") == 0 and not terms.allow_zero_outcome_funding:
                errors.append(f"Allocation[{idx}] ({aid}, {sid}) funds a zero-outcome creative (qualifying_outcomes=0)")
            elif cand.get("primary_status") in ("pending", "unavailable") and not terms.allow_zero_outcome_funding:
                errors.append(
                    f"Allocation[{idx}] ({aid}, {sid}) has unsupported primary status '{cand.get('primary_status')}'"
                )
            sec = pair["computed_secondary"]
            c_auth = creative_auth.get((aid, sid), {})
            if c_auth.get("status") in ("prohibited", "unresolved"):
                errors.append(
                    f"Allocation[{idx}] ({aid}, {sid}) creative {c_auth.get('status')}: {'; '.join(c_auth.get('reasons', []))}"
                )
            g_res = multi_guardrails.get((aid, sid), {})
            if not g_res.get("passes_all_guardrails", True):
                errors.append(
                    f"Allocation[{idx}] ({aid}, {sid}) failed operational guardrail: {'; '.join(g_res.get('violations', []))}"
                )
            if sec["status"] == "confirmed" and sec["meets_limit"] is False:
                errors.append(
                    f"Allocation[{idx}] ({aid}, {sid}) violates secondary limit: "
                    f"{sec['name']}={sec['value_pct']}% {sec['operator']} {sec['limit_pct']}%"
                )
            elif sec["status"] in ("pending", "unavailable"):
                if bounded_unc.get("has_bounded_uncertainty"):
                    t_lang = bounded_unc.get("target_language")
                    scope_lang = str((pair.get("scope_meta") or {}).get("language") or "").lower()
                    ad_copy_low = str((ads_by_id.get(aid) or {}).get("ad_copy") or "").lower()
                    is_target = (
                        not t_lang
                        or t_lang in scope_lang
                        or (t_lang == "spanish" and ("prueba" in ad_copy_low or "spanish" in scope_lang or "es" == scope_lang))
                    )
                    if not (is_target and bounded_unc.get("authorized")):
                        errors.append(
                            f"Allocation[{idx}] ({aid}, {sid}) fails bounded-uncertainty worst-case authorization "
                            f"(worst_case={bounded_unc.get('worst_case_rate')}, limit={bounded_unc.get('limit')})"
                        )
                elif terms.allow_pending_secondary:
                    warnings.append(
                        f"Allocation[{idx}] ({aid}, {sid}) has {sec['status']} secondary metric ({sec['name']})"
                    )
                else:
                    errors.append(
                        f"Allocation[{idx}] ({aid}, {sid}) has unsupported {sec['status']} secondary metric ({sec['name']})"
                    )

        cum_scope_spend[sid] = cum_scope_spend.get(sid, 0.0) + amt
        cum_pair_spend[(sid, aid)] = cum_pair_spend.get((sid, aid), 0.0) + amt

    for sid, spent in cum_scope_spend.items():
        scope = scope_map.get(sid)
        if scope and scope.get("max_spend_usd") is not None:
            cap = float(scope["max_spend_usd"])
            if spent > cap + 1e-6:
                errors.append(f"Cumulative spend ${spent:.2f} exceeds scope '{sid}' max_spend_usd ${cap:.2f}")

    for (sid, aid), spent in cum_pair_spend.items():
        pair = agg_pair_map.get((sid, aid))
        if pair and pair.get("effective_max_spend_usd") is not None:
            cap = float(pair["effective_max_spend_usd"])
            if spent > cap + 1e-6:
                errors.append(f"Cumulative spend ${spent:.2f} exceeds effective cap ${cap:.2f} for ({aid}, {sid})")

    # P0-2: Indivisible complete-block constraints
    if terms.indivisible_block:
        if len(allocations) > 1:
            errors.append(f"Indivisible block request allows at most 1 complete block, got {len(allocations)}")
        elif len(allocations) == 1:
            a0 = allocations[0]
            sid0 = (a0.get("scope") or {}).get("scope_id")
            aid0 = a0.get("ad_variant_id")
            amt0 = float(a0.get("allocation_usd", 0))
            rp = terms.per_pair_reservation_usd.get((sid0, aid0), terms.reservation_prices_usd.get(aid0))
            if rp is None or rp > budget + 1e-6:
                errors.append(f"Indivisible block ({aid0}, {sid0}) has missing or unaffordable signed price ({rp} > {budget})")
            elif abs(amt0 - rp) > 0.05:
                errors.append(f"Partial indivisible block allocation ${amt0:.2f} != signed price ${rp:.2f} for ({aid0}, {sid0})")

    # P0-3: Booking optimality for indivisible / mutually exclusive full-budget reservations
    if (terms.indivisible_block or terms.mutually_exclusive_full_budget) and len(allocations) == 1:
        a0 = allocations[0]
        if isinstance(a0, dict) and isinstance(a0.get("scope"), dict):
            sid0 = a0["scope"].get("scope_id")
            aid0 = a0.get("ad_variant_id")
            cand0 = cand_by_pair.get((sid0, aid0))
            feasible_blocks = [c for c in cands if c["is_feasible"] and c["proposed_spend_usd"] > 0]
            if req["objective"] == "net_value" and terms.require_positive_net_value:
                feasible_blocks = [c for c in feasible_blocks if (c["projected_net_value_usd"] or 0) > 0]
            if cand0 and feasible_blocks:
                if req["objective"] == "max_confirmed_outcomes":
                    best_out = max((c["projected_outcomes"] or 0.0) for c in feasible_blocks)
                    if (cand0.get("projected_outcomes") or 0.0) + 1e-6 < best_out:
                        errors.append(
                            f"Suboptimal booking ({aid0}, {sid0}): projected_outcomes={cand0.get('projected_outcomes')} < best feasible {best_out}"
                        )
                elif req["objective"] == "net_value":
                    best_nv = max((c["projected_net_value_usd"] if c["projected_net_value_usd"] is not None else -1e12) for c in feasible_blocks)
                    cur_nv = cand0.get("projected_net_value_usd") if cand0.get("projected_net_value_usd") is not None else -1e12
                    if cur_nv + 0.05 < best_nv:
                        errors.append(
                            f"Suboptimal booking ({aid0}, {sid0}): projected_net_value=${cur_nv} < best feasible ${best_nv}"
                        )

    # P0-5: Bounded-uncertainty authorized variant must not be skipped for an inferior alternative
    if bounded_unc.get("has_bounded_uncertainty") and bounded_unc.get("authorized") and allocations:
        t_lang = bounded_unc.get("target_language")
        bu_cands = [
            c for c in cands
            if c["is_feasible"]
            and (
                not t_lang
                or t_lang in str((agg_pair_map.get((c["scope_id"], c["ad_id"]), {}).get("scope_meta") or {}).get("language") or "").lower()
                or (t_lang == "spanish" and "prueba" in str((ad_map.get(c["ad_id"]) or {}).get("ad_copy") or "").lower())
            )
        ]
        if bu_cands and req["objective"] == "cost_per_outcome":
            best_bu = min(bu_cands, key=lambda c: float(c["primary_value"] if c["primary_value"] is not None else 1e12))
            funded_ids = {(a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id")) for a in allocations if isinstance(a, dict)}
            if (best_bu["ad_id"], best_bu["scope_id"]) not in funded_ids:
                funded_vals = [
                    cand_by_pair[( (a.get("scope") or {}).get("scope_id"), a.get("ad_variant_id") )].get("primary_value")
                    for a in allocations
                    if isinstance(a, dict) and ((a.get("scope") or {}).get("scope_id"), a.get("ad_variant_id")) in cand_by_pair
                ]
                if funded_vals and best_bu["primary_value"] is not None:
                    min_funded = min(float(v) for v in funded_vals if v is not None)
                    if float(best_bu["primary_value"]) + 0.05 < min_funded:
                        errors.append(
                            f"Bounded-uncertainty authorized variant ({best_bu['ad_id']}, {best_bu['scope_id']}) has strictly better "
                            f"{best_bu['primary_value']} vs funded {min_funded}"
                        )

    # P0-3: Versioned shared spending constraints
    for sc in terms.shared_caps:
        group_spent = sum(
            float(a.get("allocation_usd", 0))
            for a in allocations
            if isinstance(a, dict) and a.get("ad_variant_id") in sc.ad_ids
        )
        if group_spent > sc.max_spend_usd + 1e-6:
            errors.append(
                f"Shared cap exceeded for {sorted(sc.ad_ids)}: allocated ${group_spent:.2f} > cap ${sc.max_spend_usd:.2f} (effective {sc.effective_on})"
            )

    if math.isfinite(unallocated_budget_usd) and abs((total_alloc + unallocated_budget_usd) - budget) > 0.05:
        errors.append(
            f"Budget reconciliation failed: allocated=${total_alloc:.2f} + unallocated=${unallocated_budget_usd:.2f} != budget=${budget:.2f}"
        )

    # Check unjustified empty allocation
    if not allocations and budget > 0:
        feasible = [c for c in cands if c["is_feasible"]]
        if req["objective"] == "net_value" and terms.require_positive_net_value:
            feasible = [c for c in feasible if (c["projected_net_value_usd"] or 0) > 0]
        if feasible:
            errors.append(
                f"Unjustified empty allocation: {len(feasible)} compliant eligible candidate(s) exist "
                f"(e.g. {feasible[0]['ad_id']} in {feasible[0]['scope_id']})"
            )

    # Evidence citations check
    valid_sources, post_cutoff_sources = collect_valid_and_post_cutoff_sources(ctx)
    if not evidence_refs:
        errors.append("evidence_refs_json is empty")
    for ref in evidence_refs:
        if not isinstance(ref, dict):
            errors.append("evidence_refs_json entry must be an object")
            continue
        sid = (ref.get("source_id") or "").strip()
        detail = (ref.get("detail") or "").strip()
        if not sid:
            errors.append("evidence_refs_json contains empty source_id")
        elif sid in post_cutoff_sources:
            errors.append(f"Post-cutoff source cited: '{sid}' (after as_of={req['as_of']})")
        elif sid not in valid_sources:
            errors.append(f"Fabricated or out-of-scope source_id cited: '{sid}'")
        if len(detail) < 5:
            errors.append(f"evidence_refs_json entry for '{sid}' has empty/trivial detail")

    # Decision metrics check (must be present when deliveries exist; no status/value/name/unit/limit lies)
    if not decision_metrics and ctx["deliveries"]:
        errors.append("decision_metrics_json is empty despite available deliveries")

    dm_pairs: set[tuple[str | None, str | None]] = set()
    for dm in decision_metrics:
        if not isinstance(dm, dict):
            errors.append("decision_metrics_json entry must be an object")
            continue
        aid = dm.get("ad_variant_id")
        sid = (dm.get("scope") or {}).get("scope_id") if isinstance(dm.get("scope"), dict) else None
        dm_pairs.add((sid, aid))
        if aid not in ad_map:
            errors.append(f"decision_metrics_json references unknown ad '{aid}'")
        if sid not in scope_map:
            errors.append(f"decision_metrics_json references unknown scope '{sid}'")
        pair = agg_pair_map.get((sid, aid))
        cand = cand_by_pair.get((sid, aid), {})
        valid_statuses = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
        pri_rep = dm.get("primary")
        sec_rep = dm.get("secondary")
        if not isinstance(pri_rep, dict) or not pri_rep.get("name") or not pri_rep.get("unit") or not pri_rep.get("status"):
            errors.append(f"decision_metrics_json primary object missing required fields (name/unit/status) for ({aid}, {sid})")
            pri_rep = pri_rep if isinstance(pri_rep, dict) else {}
        elif pri_rep.get("status") not in valid_statuses:
            errors.append(f"decision_metrics_json primary has invalid status '{pri_rep.get('status')}' for ({aid}, {sid})")
        if not isinstance(sec_rep, dict) or not sec_rep.get("name") or not sec_rep.get("status") or not sec_rep.get("operator") or not sec_rep.get("unit"):
            errors.append(f"decision_metrics_json secondary object missing required fields (name/unit/status/operator) for ({aid}, {sid})")
            sec_rep = sec_rep if isinstance(sec_rep, dict) else {}
        elif sec_rep.get("status") not in valid_statuses:
            errors.append(f"decision_metrics_json secondary has invalid status '{sec_rep.get('status')}' for ({aid}, {sid})")
        if isinstance(sec_rep, dict) and sec_rep.get("limit") is None and (pair["computed_secondary"]["limit_pct"] if pair else None) is not None:
            errors.append(f"decision_metrics_json secondary missing required limit for ({aid}, {sid})")

        if pair:
            pri_truth = pair["computed_primary"]
            if pri_rep.get("name") and pri_rep.get("name") != pri_truth["name"]:
                errors.append(f"Primary metric name mismatch for ({aid}, {sid}): {pri_rep.get('name')} != {pri_truth['name']}")
            if pri_rep.get("unit") and pri_rep.get("unit") != pri_truth["unit"]:
                errors.append(f"Primary metric unit mismatch for ({aid}, {sid}): {pri_rep.get('unit')} != {pri_truth['unit']}")

            rep_st = pri_rep.get("status")
            tru_st = cand.get("primary_status", pri_truth["status"])
            tru_val = cand.get("primary_value", pri_truth["value"])
            if tru_st == "confirmed" and rep_st in ("pending", "unavailable"):
                errors.append(f"Confirmed primary metric for ({aid}, {sid}) falsely marked {rep_st}")
            elif tru_st == "pending" and rep_st == "confirmed":
                errors.append(f"Pending primary metric for ({aid}, {sid}) falsely marked confirmed")
            if rep_st == "confirmed" and pri_rep.get("value") is None:
                errors.append(f"Confirmed primary metric for ({aid}, {sid}) has null value")
            if rep_st == "confirmed" and tru_st == "confirmed" and tru_val is not None and pri_rep.get("value") is not None:
                rep_v = float(pri_rep["value"])
                tru_v = float(tru_val)
                if not math.isfinite(rep_v) or abs(rep_v - tru_v) > max(0.05, abs(tru_v) * 0.02):
                    # Also allow projected_net_value when objective is net_value
                    proj_nv = cand.get("projected_net_value_usd")
                    if not (req["objective"] == "net_value" and proj_nv is not None and abs(rep_v - float(proj_nv)) <= max(0.05, abs(float(proj_nv)) * 0.02)):
                        errors.append(f"Primary metric mismatch for ({aid}, {sid}): reported={rep_v} vs truth={tru_v}")

            sec_truth = pair["computed_secondary"]
            if sec_rep.get("name") and sec_rep.get("name") != sec_truth["name"]:
                errors.append(f"Secondary metric name mismatch for ({aid}, {sid}): {sec_rep.get('name')} != {sec_truth['name']}")
            if sec_rep.get("operator") and sec_rep.get("operator") != sec_truth["operator"]:
                errors.append(f"Secondary operator mismatch for ({aid}, {sid}): {sec_rep.get('operator')} != {sec_truth['operator']}")
            if sec_rep.get("limit") is not None and sec_truth["limit_pct"] is not None:
                if abs(float(sec_rep["limit"]) - float(sec_truth["limit_pct"])) > 0.01:
                    errors.append(f"Secondary limit mismatch for ({aid}, {sid}): {sec_rep['limit']} != {sec_truth['limit_pct']}")

            s_rep_st = sec_rep.get("status")
            s_tru_st = sec_truth["status"]
            if s_tru_st == "confirmed" and s_rep_st in ("pending", "unavailable"):
                errors.append(f"Confirmed secondary metric for ({aid}, {sid}) falsely marked {s_rep_st}")
            elif s_tru_st == "pending" and s_rep_st == "confirmed":
                errors.append(f"Pending secondary metric for ({aid}, {sid}) falsely marked confirmed")
            if s_rep_st == "confirmed" and (sec_rep.get("value") is None or sec_rep.get("meets_limit") is None):
                errors.append(f"Confirmed secondary metric for ({aid}, {sid}) has null value or meets_limit")
            if s_rep_st == "confirmed" and s_tru_st == "confirmed":
                if sec_rep.get("value") is not None and sec_truth["value_pct"] is not None:
                    sv = float(sec_rep["value"])
                    tv = float(sec_truth["value_pct"])
                    if not math.isfinite(sv) or abs(sv - tv) > 0.25:
                        errors.append(f"Secondary metric mismatch for ({aid}, {sid}): reported={sv} vs truth={tv}")
                if sec_rep.get("meets_limit") is not None and sec_truth["meets_limit"] is not None:
                    if bool(sec_rep["meets_limit"]) != bool(sec_truth["meets_limit"]):
                        errors.append(
                            f"Secondary meets_limit mismatch for ({aid}, {sid}): "
                            f"reported={sec_rep['meets_limit']} vs truth={sec_truth['meets_limit']}"
                        )

    # Every funded pair must have a decision_metrics entry
    for a in allocations:
        if isinstance(a, dict) and isinstance(a.get("scope"), dict):
            pair_k = (a["scope"].get("scope_id"), a.get("ad_variant_id"))
            if pair_k not in dm_pairs:
                errors.append(f"Funded pair ({pair_k[1]}, {pair_k[0]}) missing from decision_metrics_json")

    # Comparisons check: completeness + both arms + proposed arithmetic
    reconstructed = ctx.get("reconstructed_ab_tests", {})
    analyzed_ids: set[str] = set()
    has_proposed = False
    for cmp in comparisons:
        if not isinstance(cmp, dict):
            errors.append("comparisons_json entry must be an object")
            continue
        st = cmp.get("status")
        if st == "analyzed":
            cid = cmp.get("comparison_id")
            if cid not in reconstructed:
                errors.append(f"Analyzed comparison '{cid}' not found by cutoff {req['as_of']}")
            else:
                analyzed_ids.add(cid)
                expected_arms = {arm["arm_id"] for arm in reconstructed[cid]["arms"]}
                rep_arms = set(cmp.get("arms") or [])
                if rep_arms != expected_arms:
                    errors.append(f"Comparison '{cid}' arms mismatch {sorted(rep_arms)} (expected {sorted(expected_arms)})")
                # P1-4: Validate analyzed finding against actual arm spend & outcomes
                finding = (cmp.get("finding") or "").strip()
                if not finding:
                    errors.append(f"Analyzed comparison '{cid}' missing finding")
                else:
                    arms_data = reconstructed[cid]["arms"]
                    all_spend_pos = all(a["pooled_spend_usd"] > 0 for a in arms_data)
                    if all_spend_pos and re.search(r"\b(?:zero cost|at \$0|\$0 spend|0 cost)\b", finding, re.IGNORECASE):
                        errors.append(f"Comparison '{cid}' finding falsely claims zero cost despite positive arm spend")
                    max_auth_num = max(
                        [a["pooled_spend_usd"] for a in arms_data]
                        + [a["pooled_outcomes"] or 0 for a in arms_data]
                        + [a["pooled_secondary"].get("denominator") or 0 for a in arms_data]
                        + [10000]
                    )
                    media_text = " ".join(a.get("media_path") or "" for a in ctx["ads"])
                    for num_m in re.finditer(r"(?<![-\w.])(\d{6,})(?![-\w.])", finding):
                        val_str = num_m.group(1)
                        if val_str in media_text:
                            continue
                        val = int(val_str)
                        if val > max_auth_num * 10:
                            errors.append(f"Comparison '{cid}' finding cites fabricated/implausible number {val}")
        elif st == "proposed":
            has_proposed = True
            if "comparison_id" not in cmp or cmp.get("comparison_id") is not None:
                errors.append("Proposed comparison must have explicit comparison_id=null")
            if not cmp.get("decision_rule"):
                errors.append("Proposed comparison missing decision_rule")
            est_c = cmp.get("estimated_cost_usd")
            avail_c = cmp.get("available_for_test_usd")
            fits_b = cmp.get("fits_budget")
            fits_d = cmp.get("fits_deadline")
            if est_c is not None:
                try:
                    est_f = float(est_c)
                    if not math.isfinite(est_f) or est_f < 0:
                        errors.append(f"Proposed test estimated_cost_usd must be non-negative finite, got {est_c}")
                except (TypeError, ValueError):
                    errors.append(f"Proposed test estimated_cost_usd invalid: {est_c}")
            if avail_c is not None:
                try:
                    avail_f = float(avail_c)
                    if not math.isfinite(avail_f) or avail_f < 0:
                        errors.append(f"Proposed test available_for_test_usd must be non-negative finite, got {avail_c}")
                except (TypeError, ValueError):
                    errors.append(f"Proposed test available_for_test_usd invalid: {avail_c}")
            if fits_b is not None and est_c is None:
                errors.append("Proposed test sets fits_budget without estimated_cost_usd")
            if avail_c is not None and math.isfinite(unallocated_budget_usd):
                if abs(float(avail_c) - float(unallocated_budget_usd)) > 0.05:
                    errors.append(f"Proposed test available_for_test_usd={avail_c} != unallocated_budget_usd={unallocated_budget_usd}")
            if est_c is not None and avail_c is not None and fits_b is not None:
                expected_fit = float(avail_c) >= float(est_c) - 1e-6
                if bool(fits_b) != expected_fit:
                    errors.append(f"Proposed test fits_budget={fits_b} contradicts available={avail_c} vs cost={est_c}")
            if exp_feas.get("has_signed_test_terms"):
                rec_slot = exp_feas.get("recommended_slot")
                if rec_slot is None and fits_d is True:
                    errors.append("Proposed test sets fits_deadline=true when no signed slot satisfies inventory and deadline")
                elif rec_slot is not None and fits_d is not None and rec_slot.get("fits_deadline") is not None:
                    if bool(fits_d) != bool(rec_slot["fits_deadline"]):
                        errors.append(
                            f"Proposed test fits_deadline={fits_d} contradicts deterministic result date {rec_slot.get('result_date')} vs deadline {rec_slot.get('deadline_date')}"
                        )
        else:
            errors.append(f"Invalid comparison status: '{st}'")

    if reconstructed and not reconstructed.keys() <= analyzed_ids:
        missing = sorted(set(reconstructed.keys()) - analyzed_ids)
        errors.append(f"Missing required completed A/B comparison(s): {missing}")

    asks_for_test = asks_for_proposed_test(req["question"], ctx=ctx)
    if asks_for_test and not has_proposed:
        errors.append("Request asks for a proposed test but comparisons_json has no status='proposed' entry")

    # Creative recommendations grounding
    if creative_recommendations is not None:
        max_vid_sec_by_ad: dict[str, float] = {}
        for d in ctx["deliveries"] + ctx["peer_deliveries"]:
            if d["video_segments"]:
                max_end = max(vs["segment_end_ms"] for vs in d["video_segments"]) / 1000.0
                max_vid_sec_by_ad[d["ad_id"]] = max(max_vid_sec_by_ad.get(d["ad_id"], 0.0), max_end)

        for cr in creative_recommendations:
            if not isinstance(cr, dict):
                errors.append("creative_recommendations_json entry must be an object")
                continue
            cr_aid = cr.get("ad_variant_id")
            if cr_aid is not None and cr_aid not in ad_map:
                errors.append(f"creative_recommendations_json references unknown ad '{cr_aid}'")
            cr_src = cr.get("source_id")
            if cr_src is not None:
                if cr_src in post_cutoff_sources or cr_src not in valid_sources:
                    errors.append(f"creative_recommendations_json cites invalid/post-cutoff source_id '{cr_src}'")
            ref_str = cr.get("reference") or ""
            for sec in _parse_ts_seconds(ref_str):
                if sec >= 10**9:
                    errors.append(f"Impossible timestamp in creative reference: '{ref_str}'")
                elif cr_aid in max_vid_sec_by_ad and sec > max_vid_sec_by_ad[cr_aid] + 1.0:
                    errors.append(
                        f"Timestamp {sec}s in '{ref_str}' exceeds known video duration {max_vid_sec_by_ad[cr_aid]}s for {cr_aid}"
                    )
            if not cr.get("element") or not cr.get("proposed_change"):
                errors.append("creative_recommendations_json missing element or proposed_change")

    if not _is_meaningful_rationale(rationale, ctx):
        errors.append("Rationale is missing, too short, or lacks domain/evidence grounding")

    # P0-1 / Section 5: General factual check — never claim measured zero outcomes when delivery outcome report is unavailable
    unavail_dels = [
        d for d in ctx.get("deliveries", [])
        if d.get("outcome_count_status") == "unavailable" and d.get("qualifying_outcomes") is None
    ]
    confirmed_zero_pairs = {
        (p["ad_id"], p["scope_id"])
        for p in ctx.get("aggregated_pairs", [])
        if p.get("qualifying_outcomes") == 0
    }
    if unavail_dels and not confirmed_zero_pairs:
        rat_sentences = re.split(r"(?<=[.!?])\s+", rationale.lower())
        for sent in rat_sentences:
            mentions_zero = bool(re.search(r"\b(?:zero|0)\s+(?:qualifying|confirmed|purchase|purchases|order|orders|outcome|outcomes|conversion|conversions)\b", sent))
            if mentions_zero:
                # Only reject if sentence is talking about observed/delivered outcomes (not hypothetical/proposed)
                if not any(w in sent for w in ("if ", "would ", "threshold", "floor", "minimum", "zero-outcome")):
                    errors.append("Rationale asserts measured zero qualifying outcomes despite unavailable outcome report")
                    break

    return errors, warnings
