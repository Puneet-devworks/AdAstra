"""Normalized context builder with strict as_of cutoff enforcement.

Decouples the optimization engine from raw competition SQLite files by supporting
both normalized in-memory/database record sets and optional SQLite datasets.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DATASET_DIR = REPO_ROOT / "demo"


def _latest_by_key(
    rows: list[dict[str, Any]],
    key_fields: tuple[str, ...],
    date_field: str = "reported_on",
    tie_field: str = "report_id",
) -> list[dict[str, Any]]:
    """Keep the row with the latest date_field (breaking ties deterministically) for each key."""
    best: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        k = tuple(row[f] for f in key_fields)
        prev = best.get(k)
        if prev is None:
            best[k] = row
        else:
            cur_key = (row.get(date_field) or "", row.get(tie_field) or "")
            prev_key = (prev.get(date_field) or "", prev.get(tie_field) or "")
            if cur_key >= prev_key:
                best[k] = row
    return list(best.values())


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    return float(val)


def _check_secondary_limit(value_pct: float | None, operator: str, limit_pct: float | None) -> bool | None:
    if value_pct is None or limit_pct is None:
        return None
    if operator == "<=":
        return value_pct <= limit_pct + 1e-9
    if operator == ">=":
        return value_pct >= limit_pct - 1e-9
    return None


def _ms_to_ts(ms: int) -> str:
    total_s = ms // 1000
    m, s = divmod(total_s, 60)
    return f"{m:02d}:{s:02d}"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _compute_primary_metric(
    objective: str,
    spend_usd: float,
    outcome_count: int | None,
    status: str,
    outcome_value_usd: float | None,
    incentive_cost_usd: float,
) -> dict[str, Any]:
    unit = "count" if objective == "max_confirmed_outcomes" else "USD"
    val: float | None = None
    out_status = status
    if status == "confirmed" and outcome_count is not None:
        if objective == "cost_per_outcome":
            if outcome_count > 0:
                val = round(spend_usd / outcome_count, 4)
            else:
                out_status = "unavailable"
        elif objective == "max_confirmed_outcomes":
            val = float(outcome_count)
        elif objective == "net_value":
            if outcome_value_usd is not None:
                val = round(outcome_count * (outcome_value_usd - incentive_cost_usd) - spend_usd, 4)
            else:
                out_status = "unavailable"
    return {
        "name": objective,
        "value": val,
        "unit": unit,
        "status": out_status,
    }


def build_case_context_from_records(
    request: dict[str, Any],
    *,
    campaign_brief: dict[str, Any] | None = None,
    scopes: list[dict[str, Any]],
    ads: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    ad_limits: list[dict[str, Any]] | None = None,
    outcome_reports: list[dict[str, Any]] | None = None,
    secondary_reports: list[dict[str, Any]] | None = None,
    video_segments: list[dict[str, Any]] | None = None,
    ab_tests: list[dict[str, Any]] | None = None,
    media_observations_by_sha: dict[str, str] | None = None,
    media_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build deterministic cutoff-enforced engine context from normalized records."""
    as_of = str(request["as_of"])
    campaign_id = str(request["campaign_id"])
    objective = str(request["objective"])
    success_event = str(request.get("success_event") or "qualifying_order")
    secondary_metric = str(request.get("secondary_metric") or "complaint_rate")
    secondary_operator = str(request.get("secondary_operator") or "<=")
    secondary_limit_pct = _safe_float(request.get("secondary_limit_pct"))
    outcome_value_usd = _safe_float(request.get("outcome_value_usd"))
    incentive_cost_usd = _safe_float(request.get("incentive_cost_usd")) or 0.0

    ad_limits = ad_limits or []
    outcome_reports = outcome_reports or []
    secondary_reports = secondary_reports or []
    video_segments = video_segments or []
    ab_tests = ab_tests or []

    brief = campaign_brief or {
        "campaign_id": campaign_id,
        "file": f"{campaign_id}.md",
        "title": campaign_id,
        "content": "",
    }

    case_scopes = [dict(s) for s in scopes if s.get("campaign_id") == campaign_id]
    scope_by_id = {s["scope_id"]: s for s in case_scopes}
    scope_ids = set(scope_by_id.keys())

    # Track post-cutoff IDs for strict cutoff enforcement validation
    post_cutoff_ids: set[str] = set()

    # Cutoff-valid ad_limits
    valid_limits: list[dict[str, Any]] = []
    for lim in ad_limits:
        if lim.get("scope_id") in scope_ids:
            if (lim.get("reported_on") or "") > as_of or (lim.get("effective_on") or "") > as_of:
                post_cutoff_ids.add(str(lim["limit_id"]))
            else:
                valid_limits.append(lim)
    latest_limits = _latest_by_key(valid_limits, ("scope_id", "ad_id"), "effective_on", "limit_id")
    limit_by_pair = {(r["scope_id"], r["ad_id"]): r for r in latest_limits}

    # Deliveries up to as_of
    case_deliveries = [
        dict(d)
        for d in deliveries
        if d.get("campaign_id") == campaign_id and (d.get("delivery_date") or "") <= as_of
    ]
    in_scope_deliveries = [d for d in case_deliveries if d.get("scope_id") in scope_ids]
    peer_deliveries = [d for d in case_deliveries if d.get("scope_id") not in scope_ids]
    all_del_ids = {d["delivery_id"] for d in case_deliveries}

    # Cutoff-valid outcomes
    valid_outcomes: list[dict[str, Any]] = []
    for o in outcome_reports:
        if o.get("delivery_id") in all_del_ids:
            if (o.get("reported_on") or "") > as_of:
                post_cutoff_ids.add(str(o["report_id"]))
            else:
                valid_outcomes.append(o)
    outcomes_by_del: dict[str, list[dict[str, Any]]] = {}
    for row in _latest_by_key(valid_outcomes, ("delivery_id", "event"), "reported_on", "report_id"):
        outcomes_by_del.setdefault(row["delivery_id"], []).append(row)

    # Cutoff-valid secondary reports
    valid_secondary: list[dict[str, Any]] = []
    for sr in secondary_reports:
        if sr.get("delivery_id") in all_del_ids:
            if (sr.get("reported_on") or "") > as_of:
                post_cutoff_ids.add(str(sr["report_id"]))
            else:
                valid_secondary.append(sr)
    secondary_by_del: dict[str, list[dict[str, Any]]] = {}
    for row in _latest_by_key(valid_secondary, ("delivery_id", "metric"), "reported_on", "report_id"):
        secondary_by_del.setdefault(row["delivery_id"], []).append(row)

    # Cutoff-valid video segments
    video_by_del: dict[str, list[dict[str, Any]]] = {}
    for vs in video_segments:
        if vs.get("delivery_id") in all_del_ids:
            if (vs.get("reported_on") or "") > as_of:
                post_cutoff_ids.add(str(vs["segment_report_id"]))
            else:
                item = dict(vs)
                item["timestamp_range"] = item.get("timestamp_range") or (
                    f"{_ms_to_ts(int(item['segment_start_ms']))}-{_ms_to_ts(int(item['segment_end_ms']))}"
                )
                video_by_del.setdefault(item["delivery_id"], []).append(item)

    # Cutoff-valid A/B tests
    ab_tests_by_comp: dict[str, list[dict[str, Any]]] = {}
    for ab in ab_tests:
        if ab.get("delivery_id") in all_del_ids:
            if (ab.get("reported_on") or "") > as_of:
                post_cutoff_ids.add(str(ab["comparison_id"]))
            else:
                ab_tests_by_comp.setdefault(ab["comparison_id"], []).append(dict(ab))

    def summarize_delivery(d: dict[str, Any]) -> dict[str, Any]:
        did = d["delivery_id"]
        sid = d["scope_id"]
        aid = d["ad_id"]
        scope = scope_by_id.get(sid)
        lim = limit_by_pair.get((sid, aid))
        spend = float(d["spend_usd"])

        d_outcomes = outcomes_by_del.get(did, [])
        matching_o = [o for o in d_outcomes if o.get("event") == success_event]
        if matching_o:
            o_row = matching_o[0]
            settles_on = str(o_row.get("settles_on") or "")
            is_unsettled = bool(settles_on and settles_on > as_of) or o_row.get("status") == "pending"
            if not is_unsettled and o_row.get("count") is not None and o_row.get("status", "confirmed") == "confirmed":
                o_count: int | None = int(o_row["count"])
                o_status = "confirmed"
            else:
                o_count = None
                o_status = "pending" if is_unsettled else "unavailable"
        else:
            o_count = None
            o_status = "unavailable"

        d_sec = secondary_by_del.get(did, [])
        matching_s = [s for s in d_sec if s.get("metric") == secondary_metric]
        if matching_s:
            s_row = matching_s[0]
            s_settles = str(s_row.get("settles_on") or "")
            s_unsettled = bool(s_settles and s_settles > as_of) or s_row.get("status") == "pending"
            if (
                not s_unsettled
                and s_row.get("status", "confirmed") == "confirmed"
                and s_row.get("numerator") is not None
                and s_row.get("denominator") not in (None, 0)
            ):
                s_num: int | None = int(s_row["numerator"])
                s_den: int | None = int(s_row["denominator"])
                s_val: float | None = round((s_num / s_den) * 100.0, 4)
                s_status = "confirmed"
                s_meets = _check_secondary_limit(s_val, secondary_operator, secondary_limit_pct)
            else:
                s_num, s_den, s_val, s_meets = None, None, None, None
                s_status = "pending" if s_unsettled else "unavailable"
        else:
            s_num, s_den, s_val, s_meets = None, None, None, None
            s_status = "unavailable"

        scope_cap = _safe_float(scope.get("max_spend_usd")) if scope else None
        ad_cap = _safe_float(lim.get("max_spend_usd")) if lim else None
        caps = [c for c in (scope_cap, ad_cap) if c is not None]
        eff_cap = min(caps) if caps else None

        eligible_flag = 1 if (scope and scope.get("eligible") in (1, True)) else 0

        return {
            "delivery_id": did,
            "campaign_id": d["campaign_id"],
            "scope_id": sid,
            "ad_id": aid,
            "spend_usd": spend,
            "delivery_date": d["delivery_date"],
            "served_duration_ms": d.get("served_duration_ms"),
            "eligible": eligible_flag,
            "scope_max_spend_usd": scope_cap,
            "ad_limit": lim,
            "effective_max_spend_usd": eff_cap,
            "remaining_capacity": _safe_float(lim.get("remaining_capacity")) if lim else None,
            "outcomes": d_outcomes,
            "qualifying_outcomes": o_count,
            "outcome_count_status": o_status,
            "computed_primary": _compute_primary_metric(
                objective, spend, o_count, o_status, outcome_value_usd, incentive_cost_usd
            ),
            "secondary_reports": d_sec,
            "computed_secondary": {
                "name": secondary_metric,
                "value_pct": s_val,
                "numerator": s_num,
                "denominator": s_den,
                "status": s_status,
                "operator": secondary_operator,
                "limit_pct": secondary_limit_pct,
                "meets_limit": s_meets,
            },
            "video_segments": video_by_del.get(did, []),
        }

    delivery_summaries = [summarize_delivery(d) for d in in_scope_deliveries]
    peer_summaries = [summarize_delivery(d) for d in peer_deliveries]

    # Aggregate by (scope_id, ad_id)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for ds in delivery_summaries:
        grouped.setdefault((ds["scope_id"], ds["ad_id"]), []).append(ds)

    aggregated_pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for (sid, aid), group in grouped.items():
        total_spend = round(sum(g["spend_usd"] for g in group), 4)
        o_statuses = [g["outcome_count_status"] for g in group]
        if all(st == "confirmed" for st in o_statuses):
            total_out: int | None = sum(int(g["qualifying_outcomes"] or 0) for g in group)
            agg_o_status = "confirmed"
        elif any(st == "pending" for st in o_statuses):
            total_out = None
            agg_o_status = "pending"
        else:
            total_out = None
            agg_o_status = "unavailable"

        agg_primary = _compute_primary_metric(
            objective, total_spend, total_out, agg_o_status, outcome_value_usd, incentive_cost_usd
        )

        s_statuses = [g["computed_secondary"]["status"] for g in group]
        if all(st == "confirmed" for st in s_statuses):
            tot_num = sum(int(g["computed_secondary"]["numerator"] or 0) for g in group)
            tot_den = sum(int(g["computed_secondary"]["denominator"] or 0) for g in group)
            if tot_den > 0:
                agg_sec_val = round((tot_num / tot_den) * 100.0, 4)
                agg_sec_status = "confirmed"
                agg_meets = _check_secondary_limit(agg_sec_val, secondary_operator, secondary_limit_pct)
            else:
                agg_sec_val, agg_sec_status, agg_meets = None, "unavailable", None
        elif any(st == "pending" for st in s_statuses):
            tot_num, tot_den, agg_sec_val, agg_sec_status, agg_meets = None, None, None, "pending", None
        else:
            tot_num, tot_den, agg_sec_val, agg_sec_status, agg_meets = None, None, None, "unavailable", None

        first = group[0]
        aggregated_pairs[(sid, aid)] = {
            "scope_id": sid,
            "ad_id": aid,
            "scope_meta": scope_by_id.get(sid, {}),
            "delivery_ids": [g["delivery_id"] for g in group],
            "delivery_count": len(group),
            "eligible": first["eligible"],
            "effective_max_spend_usd": first["effective_max_spend_usd"],
            "remaining_capacity": first["remaining_capacity"],
            "spend_usd": total_spend,
            "qualifying_outcomes": total_out,
            "computed_primary": agg_primary,
            "computed_secondary": {
                "name": secondary_metric,
                "value_pct": agg_sec_val,
                "numerator": tot_num,
                "denominator": tot_den,
                "status": agg_sec_status,
                "operator": secondary_operator,
                "limit_pct": secondary_limit_pct,
                "meets_limit": agg_meets,
            },
        }

    # Reconstruct A/B tests
    del_summary_map = {ds["delivery_id"]: ds for ds in delivery_summaries + peer_summaries}
    reconstructed_ab_tests: dict[str, dict[str, Any]] = {}
    for comp_id, rows in ab_tests_by_comp.items():
        arms_map: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            arms_map.setdefault(r["arm_id"], []).append(r)

        arm_summaries: list[dict[str, Any]] = []
        for arm_id, arm_rows in sorted(arms_map.items()):
            arm_del_ids = list(dict.fromkeys(r["delivery_id"] for r in arm_rows))
            arm_dels = [del_summary_map[did] for did in arm_del_ids if did in del_summary_map]
            arm_spend = round(sum(d["spend_usd"] for d in arm_dels), 4)
            complete_dels = len(arm_dels) == len(arm_del_ids)
            o_sts = [d["outcome_count_status"] for d in arm_dels]
            if complete_dels and arm_dels and all(s == "confirmed" for s in o_sts):
                arm_out = sum(int(d["qualifying_outcomes"] or 0) for d in arm_dels)
                arm_o_status = "confirmed"
            elif any(s == "pending" for s in o_sts):
                arm_out, arm_o_status = None, "pending"
            else:
                arm_out, arm_o_status = None, "unavailable"

            arm_primary = _compute_primary_metric(
                objective, arm_spend, arm_out, arm_o_status, outcome_value_usd, incentive_cost_usd
            )

            s_sts = [d["computed_secondary"]["status"] for d in arm_dels]
            if complete_dels and arm_dels and all(s == "confirmed" for s in s_sts):
                s_num = sum(int(d["computed_secondary"]["numerator"] or 0) for d in arm_dels)
                s_den = sum(int(d["computed_secondary"]["denominator"] or 0) for d in arm_dels)
                if s_den > 0:
                    s_val = round((s_num / s_den) * 100.0, 4)
                    s_status = "confirmed"
                    s_meets = _check_secondary_limit(s_val, secondary_operator, secondary_limit_pct)
                else:
                    s_val, s_status, s_meets = None, "unavailable", None
            elif any(s == "pending" for s in s_sts):
                s_num, s_den, s_val, s_status, s_meets = None, None, None, "pending", None
            else:
                s_num, s_den, s_val, s_status, s_meets = None, None, None, "unavailable", None

            arm_summaries.append({
                "arm_id": arm_id,
                "delivery_ids": arm_del_ids,
                "ad_ids": sorted({d["ad_id"] for d in arm_dels}),
                "scope_ids": sorted({d["scope_id"] for d in arm_dels}),
                "assignment_method": arm_rows[0]["assignment_method"],
                "changed_element": arm_rows[0]["changed_element"],
                "held_fixed": arm_rows[0]["held_fixed"],
                "reported_on": arm_rows[0]["reported_on"],
                "is_complete_settled": bool(complete_dels and arm_o_status == "confirmed" and s_status == "confirmed"),
                "pooled_spend_usd": arm_spend,
                "pooled_outcomes": arm_out,
                "outcome_count_status": arm_o_status,
                "pooled_primary": arm_primary,
                "pooled_secondary": {
                    "name": secondary_metric,
                    "value_pct": s_val,
                    "numerator": s_num,
                    "denominator": s_den,
                    "status": s_status,
                    "meets_limit": s_meets,
                },
            })

        reconstructed_ab_tests[comp_id] = {
            "comparison_id": comp_id,
            "arms": arm_summaries,
            "raw_rows": rows,
        }

    case_ads = [dict(a) for a in ads if a.get("campaign_id") == campaign_id]
    if media_files is None:
        media_files = []
        for a in case_ads:
            for idx, mp in enumerate(a.get("media_paths") or []):
                sha = a.get("media_sha256") or hashlib.sha256(f"{a['ad_id']}:{mp}".encode("utf-8")).hexdigest()
                media_files.append({
                    "ad_id": a["ad_id"],
                    "ad_source": a.get("ad_source", "primary"),
                    "asset_index": idx,
                    "media_path": mp,
                    "abs_path": mp,
                    "ext": Path(mp).suffix.lower() or ".png",
                    "sha256": sha,
                })

    return {
        "request": dict(request),
        "campaign_brief": brief,
        "scopes": case_scopes,
        "ads": case_ads,
        "deliveries": delivery_summaries,
        "aggregated_pairs": list(aggregated_pairs.values()),
        "aggregated_pair_map": aggregated_pairs,
        "peer_deliveries": peer_summaries,
        "ab_tests": ab_tests_by_comp,
        "reconstructed_ab_tests": reconstructed_ab_tests,
        "media_files": media_files,
        "post_cutoff_ids": sorted(post_cutoff_ids),
        "media_observations_by_sha": dict(media_observations_by_sha or {}),
    }


def build_case_context(request: dict[str, Any]) -> dict[str, Any]:
    """Fallback adapter entrypoint using the default local storage adapter."""
    from backend.adapters.local import get_default_adapter

    adapter = get_default_adapter()
    return adapter.build_case_context(request)
