"""Deterministic enrichment of evidence_refs using cutoff-valid authoritative records."""

from __future__ import annotations

from typing import Any


def enrich_evidence_refs(
    existing_refs: list[dict[str, str]],
    ctx: dict[str, Any],
) -> list[dict[str, str]]:
    """Append missing material cutoff-valid source_ids (deduplicated, 0 API calls)."""
    req = ctx["request"]
    case_id = req["case_id"]
    sec_metric = req.get("secondary_metric") or ""
    sec_op = req.get("secondary_operator") or "<="
    sec_lim = req.get("secondary_limit_pct") or ""
    success_event = req.get("success_event") or ""

    seen: set[str] = set()
    out: list[dict[str, str]] = []

    def _add(sid: str | None, detail: str) -> None:
        s = (sid or "").strip()
        if not s or s in seen:
            return
        seen.add(s)
        out.append({"source_id": s, "detail": detail})

    for ref in existing_refs:
        if isinstance(ref, dict) and ref.get("source_id"):
            _add(ref["source_id"], str(ref.get("detail") or "").strip())

    # 1. Request constraints
    _add(
        case_id,
        f"Budget ${req['budget_usd']}, objective {req['objective']}, limit {sec_metric} {sec_op} {sec_lim}% as of {req['as_of']}",
    )

    # 2. Scopes (eligible and ineligible)
    for s in ctx.get("scopes", []):
        sid = s["scope_id"]
        loc = s.get("region") or s.get("country") or ""
        _add(
            sid,
            f"{loc} {s.get('platform')} ({s.get('audience')}), eligible={s.get('eligible')}, max_spend_usd={s.get('max_spend_usd')}",
        )

    # 3. Deliveries: limits, outcomes, secondary reports, video segments
    for d in ctx.get("deliveries", []):
        aid = d["ad_id"]
        sid = d["scope_id"]
        lim = d.get("ad_limit")
        if lim:
            _add(
                lim["limit_id"],
                f"{aid} in {sid}: max_spend_usd={lim.get('max_spend_usd')}, remaining_capacity={lim.get('remaining_capacity')}",
            )
        for o in d.get("outcomes", []):
            if o.get("event") == success_event:
                cnt_str = str(o["count"]) if o.get("count") is not None else f"pending (settles_on={o.get('settles_on')})"
                _add(
                    o["report_id"],
                    f"{aid} in {sid} ({d['delivery_id']}): {o['event']}={cnt_str} on spend ${d['spend_usd']}",
                )
        for sr in d.get("secondary_reports", []):
            if sr.get("metric") == sec_metric:
                if sr.get("numerator") is not None and sr.get("denominator"):
                    pct = round((sr["numerator"] / sr["denominator"]) * 100.0, 2)
                    val_str = f"{sr['numerator']}/{sr['denominator']} ({pct}%)"
                else:
                    val_str = f"pending (settles_on={sr.get('settles_on')})"
                _add(
                    sr["report_id"],
                    f"{aid} in {sid} ({d['delivery_id']}): {sec_metric}={val_str}",
                )
        for vs in d.get("video_segments", []):
            _add(
                vs["segment_report_id"],
                f"{aid} ({d['delivery_id']}) segment {vs['timestamp_range']}: start={vs['playbacks_at_start']}, end={vs['playbacks_at_end']}, cta_clicks={vs['cta_clicks']}",
            )

    # 4. Completed A/B comparisons
    for comp_id, comp in ctx.get("reconstructed_ab_tests", {}).items():
        arms_str = ", ".join(a["arm_id"] for a in comp.get("arms", []))
        _add(comp_id, f"Completed A/B comparison covering arms [{arms_str}]")

    return out
