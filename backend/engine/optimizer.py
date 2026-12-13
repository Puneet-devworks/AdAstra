"""Deterministic economic calculation and constraint-aware budget optimization (V2.4)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from backend.engine.creative_auth import evaluate_creative_authorization, evaluate_multi_guardrails
from backend.engine.feasibility import evaluate_bounded_uncertainty


@dataclass
class SharedCapConstraint:
    """Versioned group-level spending limit covering multiple ads."""

    ad_ids: frozenset[str]
    max_spend_usd: float
    effective_on: str
    source_id: str


@dataclass
class EconomicTerms:
    """Request-specific economic, reservation, and shared-cap parameters."""

    per_ad_contribution_usd: dict[str, float] = field(default_factory=dict)
    per_pair_contribution_usd: dict[tuple[str, str], float] = field(default_factory=dict)
    per_pair_reservation_usd: dict[tuple[str, str], float] = field(default_factory=dict)
    default_contribution_usd: float | None = None
    incentive_cost_usd: float = 0.0
    already_net_of_incentives: bool = False
    whole_outcome_floor: bool = False
    mutually_exclusive_full_budget: bool = False
    indivisible_block: bool = False
    require_positive_net_value: bool = False
    reservation_prices_usd: dict[str, float] = field(default_factory=dict)
    shared_caps: list[SharedCapConstraint] = field(default_factory=list)
    allow_pending_secondary: bool = False
    allow_zero_outcome_funding: bool = False
    source_excerpts: list[str] = field(default_factory=list)


def extract_shared_caps(ctx: dict[str, Any]) -> list[SharedCapConstraint]:
    """Extract latest cutoff-valid shared spending caps covering multiple ads."""
    req = ctx["request"]
    as_of = req["as_of"]
    q = req["question"]
    brief_text = ctx.get("campaign_brief", {}).get("content", "")
    text = f"{q}\n{brief_text}"

    # Find group members: e.g. "shared cap covers ad_135 and ad_136 together"
    ad_groups: list[frozenset[str]] = []
    for gm in re.finditer(
        r"shared\s+cap\s+covers\s+((?:ad_\d+(?:\s*(?:,|and)\s*ad_\d+)+))\s+together",
        text,
        re.IGNORECASE,
    ):
        ads = frozenset(re.findall(r"ad_\d+", gm.group(1)))
        if len(ads) >= 2:
            ad_groups.append(ads)

    if not ad_groups:
        return []

    # Find all dated shared cap amounts: "shared cap published and effective on YYYY-MM-DD (was|is) $AMOUNT"
    dated_caps: list[tuple[str, float]] = []
    for dm in re.finditer(
        r"shared\s+cap\s+(?:published\s+and\s+)?effective\s+on\s+(\d{4}-\d{2}-\d{2})\s+(?:was|is)\s+\$(\d+(?:\.\d+)?)",
        text,
        re.IGNORECASE,
    ):
        eff_date = dm.group(1)
        amt = float(dm.group(2))
        if eff_date <= as_of:
            dated_caps.append((eff_date, amt))

    if not dated_caps:
        return []

    # Select the latest applicable limit as of the request cutoff
    dated_caps.sort(key=lambda x: x[0])
    latest_date, latest_amt = dated_caps[-1]
    return [
        SharedCapConstraint(
            ad_ids=grp,
            max_spend_usd=latest_amt,
            effective_on=latest_date,
            source_id=req["case_id"],
        )
        for grp in ad_groups
    ]


def extract_economic_terms_from_text(ctx: dict[str, Any]) -> EconomicTerms:
    """Deterministically parse explicit economic, reservation, and shared-cap terms."""
    req = ctx["request"]
    q = req["question"]
    q_low = q.lower()
    brief_text = ctx.get("campaign_brief", {}).get("content", "")
    combined_req_brief = f"{q}\n{brief_text}"

    default_val = float(req["outcome_value_usd"]) if req.get("outcome_value_usd") not in (None, "") else None
    incentive = float(req["incentive_cost_usd"]) if req.get("incentive_cost_usd") not in (None, "") else 0.0

    per_ad: dict[str, float] = {}
    for m in re.finditer(r"\$(\d+(?:\.\d+)?)\s+(?:per\s+[\w\s]+?\s+)?for\s+(ad_\d+)", combined_req_brief, re.IGNORECASE):
        per_ad[m.group(2)] = float(m.group(1))
    for m in re.finditer(r"(ad_\d+)\s*(?::|at|is|=)\s*\$(\d+(?:\.\d+)?)", combined_req_brief, re.IGNORECASE):
        per_ad.setdefault(m.group(1), float(m.group(2)))

    per_pair_contrib: dict[tuple[str, str], float] = {}
    per_pair_res: dict[tuple[str, str], float] = {}
    has_indivisible_limit = False
    for d in ctx.get("deliveries", []):
        lim = d.get("ad_limit")
        if not lim:
            continue
        reason = lim.get("reason") or ""
        pair_key = (d["scope_id"], d["ad_id"])
        mc = re.search(
            r"contribution\s+is\s+\$(\d+(?:\.\d+)?)\s+per\s+qualifying",
            reason,
            re.IGNORECASE,
        )
        if not mc:
            mc = re.search(r"\$(\d+(?:\.\d+)?)\s+per\s+qualifying", reason, re.IGNORECASE)
        if mc:
            per_pair_contrib[pair_key] = float(mc.group(1))

        mr = re.search(r"full\s+\$(\d+(?:\.\d+)?)\s+booking", reason, re.IGNORECASE)
        if mr:
            per_pair_res[pair_key] = float(mr.group(1))

        mi = re.search(
            r"(?:signed\s+indivisible\s+booking[^$]*\$(\d+(?:\.\d+)?)\s+total|full\s+block\s+price)",
            reason,
            re.IGNORECASE,
        )
        if mi:
            has_indivisible_limit = True
            if mi.group(1):
                per_pair_res[pair_key] = float(mi.group(1))
            elif lim.get("max_spend_usd") is not None:
                per_pair_res[pair_key] = float(lim["max_spend_usd"])

    already_net = (
        "already reflect returns and offer credits" in q_low
        or "already net of" in q_low
    )
    indivisible = (
        has_indivisible_limit
        or "no partial blocks" in q_low
        or "no partial placement" in q_low
        or "at most one complete block" in q_low
    )
    whole_floor = (
        indivisible
        or "rounding down" in q_low
        or "round the projected count down" in q_low
        or "whole qualifying outcomes" in q_low
        or "whole outcomes" in q_low
    )
    mutually_excl = (
        indivisible
        or "full-budget alternatives" in q_low
        or "use at most one" in q_low
        or "mutually exclusive" in q_low
    )
    pos_net = "positive net value" in q_low or "pay for itself" in q_low
    shared_caps = extract_shared_caps(ctx)

    return EconomicTerms(
        per_ad_contribution_usd=per_ad,
        per_pair_contribution_usd=per_pair_contrib,
        per_pair_reservation_usd=per_pair_res,
        default_contribution_usd=default_val,
        incentive_cost_usd=incentive,
        already_net_of_incentives=already_net,
        whole_outcome_floor=whole_floor,
        mutually_exclusive_full_budget=mutually_excl,
        indivisible_block=indivisible,
        require_positive_net_value=pos_net,
        shared_caps=shared_caps,
    )


def validate_terms_against_sources(terms: EconomicTerms, ctx: dict[str, Any]) -> list[str]:
    """Verify any LLM-supplied source_excerpts actually appear in the case's authoritative text."""
    corpus = "\n".join([
        ctx["request"]["question"],
        ctx.get("campaign_brief", {}).get("content", ""),
        *[
            (d.get("ad_limit") or {}).get("reason", "")
            for d in ctx.get("deliveries", [])
            if d.get("ad_limit")
        ],
    ]).lower()
    errors: list[str] = []
    for ex in terms.source_excerpts:
        if ex and ex.strip().lower() not in corpus:
            errors.append(f"Economic excerpt not found in authoritative sources: '{ex}'")
    return errors


def compute_candidate_economics(
    ctx: dict[str, Any],
    terms: EconomicTerms,
) -> list[dict[str, Any]]:
    """Deterministically evaluate every (scope_id, ad_id) pair under the request objective & limits."""
    req = ctx["request"]
    budget = float(req["budget_usd"])
    objective = req["objective"]
    bounded_unc = evaluate_bounded_uncertainty(ctx)
    creative_auth = evaluate_creative_authorization(ctx)["pair_results"]
    multi_guardrails = evaluate_multi_guardrails(ctx)
    ads_by_id = {str(a.get("ad_id") or ""): a for a in ctx.get("ads", [])}
    candidates: list[dict[str, Any]] = []

    for pair in ctx.get("aggregated_pairs", []):
        sid = pair["scope_id"]
        aid = pair["ad_id"]
        eligible = pair.get("eligible") == 1
        rem_cap = pair.get("remaining_capacity")
        eff_cap = pair.get("effective_max_spend_usd")
        sec = pair["computed_secondary"]
        pri = pair["computed_primary"]
        hist_spend = float(pair["spend_usd"])
        hist_out = pair["qualifying_outcomes"]

        sec_ok = sec["status"] == "confirmed" and sec["meets_limit"] is True
        if not sec_ok and sec["status"] == "pending":
            if bounded_unc.get("has_bounded_uncertainty"):
                t_lang = bounded_unc.get("target_language")
                scope_lang = str((pair.get("scope_meta") or {}).get("language") or "").lower()
                ad_copy_low = str((ads_by_id.get(aid) or {}).get("ad_copy") or "").lower()
                is_target = (
                    not t_lang
                    or t_lang in scope_lang
                    or (t_lang == "spanish" and ("prueba" in ad_copy_low or "spanish" in scope_lang or "es" == scope_lang))
                )
                if is_target:
                    sec_ok = bool(bounded_unc.get("authorized"))
            elif terms.allow_pending_secondary:
                sec_ok = True

        c_auth = creative_auth.get((aid, sid), {})
        creative_ok = c_auth.get("status", "verified") != "prohibited"
        g_res = multi_guardrails.get((aid, sid), {})
        guardrail_ok = bool(g_res.get("passes_all_guardrails", True))

        cap_ok = eff_cap is None or eff_cap > 0
        rem_ok = rem_cap is None or rem_cap > 0

        # P0-1: Supported primary outcome required (confirmed positive outcomes unless explicitly permitted)
        has_positive_outcomes = hist_out is not None and hist_out > 0
        primary_supported = has_positive_outcomes or terms.allow_zero_outcome_funding

        # P0-2: Indivisible reservations must have an explicit signed reservation price <= budget
        res_price = terms.per_pair_reservation_usd.get(
            (sid, aid), terms.reservation_prices_usd.get(aid)
        )
        if terms.indivisible_block:
            if res_price is None or res_price <= 0 or res_price > budget + 1e-6:
                proposed_spend = 0.0
                block_feasible = False
            elif eff_cap is not None and eff_cap + 1e-6 < res_price:
                proposed_spend = 0.0
                block_feasible = False
            else:
                proposed_spend = res_price
                block_feasible = True
        elif terms.mutually_exclusive_full_budget:
            rp = res_price if res_price is not None else budget
            if rp > budget + 1e-6 or (eff_cap is not None and eff_cap + 1e-6 < rp):
                proposed_spend = 0.0
                block_feasible = False
            else:
                proposed_spend = rp
                block_feasible = True
        else:
            proposed_spend = budget if eff_cap is None else min(budget, float(eff_cap))
            block_feasible = proposed_spend > 0

        is_feasible = (
            eligible
            and cap_ok
            and rem_ok
            and sec_ok
            and primary_supported
            and block_feasible
            and creative_ok
            and guardrail_ok
        )

        contrib = terms.per_pair_contribution_usd.get(
            (sid, aid),
            terms.per_ad_contribution_usd.get(aid, terms.default_contribution_usd),
        )
        net_inc = 0.0 if terms.already_net_of_incentives else terms.incentive_cost_usd
        projected_outcomes: float | None = None
        projected_net_value: float | None = None
        hist_net_value: float | None = None
        marginal_net_per_dollar: float | None = None
        outcomes_per_dollar: float | None = None

        if hist_out is not None and hist_spend > 0:
            outcomes_per_dollar = hist_out / hist_spend
            if proposed_spend > 0:
                raw_proj = (proposed_spend / hist_spend) * hist_out
                projected_outcomes = (
                    float(math.floor(raw_proj + 1e-12)) if terms.whole_outcome_floor else round(raw_proj, 4)
                )
                if contrib is not None:
                    projected_net_value = round(projected_outcomes * (contrib - net_inc) - proposed_spend, 4)
            if contrib is not None:
                hist_net_value = round(hist_out * (contrib - net_inc) - hist_spend, 4)
                marginal_net_per_dollar = round(hist_net_value / hist_spend, 6)

        derived_primary_status = pri["status"]
        derived_primary_value = pri["value"]
        if objective == "net_value" and hist_out is not None and contrib is not None:
            derived_primary_status = "confirmed"
            derived_primary_value = hist_net_value

        candidates.append({
            "scope_id": sid,
            "ad_id": aid,
            "is_feasible": is_feasible,
            "eligible": eligible,
            "effective_max_spend_usd": eff_cap,
            "remaining_capacity": rem_cap,
            "reservation_price_usd": res_price,
            "secondary_status": sec["status"],
            "secondary_meets_limit": sec["meets_limit"],
            "historical_spend_usd": hist_spend,
            "qualifying_outcomes": hist_out,
            "primary_status": derived_primary_status,
            "primary_value": derived_primary_value,
            "creative_status": c_auth.get("status", "verified"),
            "creative_reasons": c_auth.get("reasons", []),
            "guardrail_violations": g_res.get("violations", []),
            "contribution_per_outcome_usd": contrib,
            "incentive_per_outcome_usd": net_inc,
            "proposed_spend_usd": round(proposed_spend, 2),
            "projected_outcomes": projected_outcomes,
            "projected_net_value_usd": projected_net_value,
            "historical_net_value_usd": hist_net_value,
            "marginal_net_value_per_dollar": marginal_net_per_dollar,
            "outcomes_per_dollar": round(outcomes_per_dollar, 6) if outcomes_per_dollar is not None else None,
        })

    def _sort_key(c: dict[str, Any]) -> tuple[int, float]:
        if not c["is_feasible"]:
            return (1, 0.0)
        if objective == "cost_per_outcome":
            val = c["primary_value"]
            return (0, float(val) if val is not None else 1e12)
        if objective == "max_confirmed_outcomes":
            if terms.indivisible_block or terms.mutually_exclusive_full_budget:
                val = c["projected_outcomes"]
            else:
                val = c["outcomes_per_dollar"]
            return (0, -float(val) if val is not None else 1e12)
        if objective == "net_value":
            if terms.mutually_exclusive_full_budget or terms.indivisible_block:
                val = c["projected_net_value_usd"]
            else:
                val = c["marginal_net_value_per_dollar"]
                if val is None:
                    val = c["projected_net_value_usd"]
            return (0, -float(val) if val is not None else 1e12)
        return (0, 0.0)

    candidates.sort(key=_sort_key)
    return candidates


def optimize_allocation(ctx: dict[str, Any], terms: EconomicTerms) -> dict[str, Any]:
    """Deterministically compute optimal constraint-compliant allocation."""
    req = ctx["request"]
    budget = float(req["budget_usd"])
    objective = req["objective"]
    scope_caps = {s["scope_id"]: s.get("max_spend_usd") for s in ctx["scopes"]}
    candidates = compute_candidate_economics(ctx, terms)

    feasible = [c for c in candidates if c["is_feasible"] and c["proposed_spend_usd"] > 0]
    if objective == "net_value" and terms.require_positive_net_value:
        feasible = [
            c for c in feasible
            if (c["projected_net_value_usd"] is not None and c["projected_net_value_usd"] > 0)
        ]

    allocations: list[dict[str, Any]] = []
    if terms.mutually_exclusive_full_budget or terms.indivisible_block:
        # Check shared caps on single block too
        for best in feasible:
            amt = best["proposed_spend_usd"]
            if amt > budget + 1e-6:
                continue
            violates_shared = any(
                amt > sc.max_spend_usd + 1e-6
                for sc in terms.shared_caps
                if best["ad_id"] in sc.ad_ids
            )
            if violates_shared:
                continue
            amt_clean = int(amt) if float(amt).is_integer() else round(amt, 2)
            allocations.append({
                "ad_variant_id": best["ad_id"],
                "scope": {"scope_id": best["scope_id"]},
                "allocation_usd": amt_clean,
            })
            break
    else:
        rem_budget = budget
        rem_scope = {sid: (float(cap) if cap is not None else float("inf")) for sid, cap in scope_caps.items()}
        rem_groups = [float(sc.max_spend_usd) for sc in terms.shared_caps]

        for c in feasible:
            if rem_budget <= 1e-6:
                break
            sid = c["scope_id"]
            aid = c["ad_id"]
            pair_cap = float(c["effective_max_spend_usd"]) if c["effective_max_spend_usd"] is not None else float("inf")
            group_caps = [
                rem_groups[idx]
                for idx, sc in enumerate(terms.shared_caps)
                if aid in sc.ad_ids
            ]
            amt = min(rem_budget, rem_scope.get(sid, float("inf")), pair_cap, *group_caps)
            if amt > 1e-6:
                amt_clean = int(amt) if float(amt).is_integer() else round(amt, 2)
                allocations.append({
                    "ad_variant_id": aid,
                    "scope": {"scope_id": sid},
                    "allocation_usd": amt_clean,
                })
                rem_budget = round(rem_budget - amt_clean, 4)
                rem_scope[sid] = round(rem_scope.get(sid, float("inf")) - amt_clean, 4)
                for idx, sc in enumerate(terms.shared_caps):
                    if aid in sc.ad_ids:
                        rem_groups[idx] = round(rem_groups[idx] - amt_clean, 4)

    spent = sum(a["allocation_usd"] for a in allocations)
    unalloc = round(budget - spent, 2)
    if float(unalloc).is_integer():
        unalloc = int(unalloc)

    return {
        "allocations": allocations,
        "unallocated_budget_usd": unalloc,
        "candidates": candidates,
        "shared_caps": [
            {"ad_ids": sorted(sc.ad_ids), "max_spend_usd": sc.max_spend_usd, "effective_on": sc.effective_on}
            for sc in terms.shared_caps
        ],
    }
