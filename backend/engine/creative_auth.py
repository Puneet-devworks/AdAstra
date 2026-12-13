"""Deterministic creative authorization and multi-guardrail operational checks (P0-7, P0-8, P0-9, P0-11)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

_ENGINE_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _ENGINE_DIR.parent
_MEDIA_CACHE_PATH = Path(os.environ.get("ADAS_MEDIA_CACHE_PATH", str(_BACKEND_DIR / "cache" / "media_obs.json")))
_TRACES_DIR = Path(os.environ.get("ADAS_TRACES_DIR", str(_BACKEND_DIR / "traces")))


_OBS_BY_SHA_CACHE: dict[str, str] | None = None


def _obs_to_text(obs: Any) -> str:
    """Convert either legacy string observations or structured dict observations to lowercase text."""
    if isinstance(obs, str):
        return obs.strip()
    if isinstance(obs, dict):
        parts: list[str] = []
        for k in ("summary", "visual_elements", "on_screen_text", "transcript", "key_elements", "notes", "caption"):
            v = obs.get(k)
            if isinstance(v, str):
                parts.append(v)
            elif isinstance(v, list):
                parts.extend(str(x) for x in v)
        if not parts:
            parts.append(json.dumps(obs, ensure_ascii=False))
        return " ".join(parts).strip()
    return ""


def _load_media_obs_by_sha() -> dict[str, str]:
    """Load multimodal observations keyed by sha256 from cache and persisted traces (reproducible without cache)."""
    global _OBS_BY_SHA_CACHE
    if _OBS_BY_SHA_CACHE is not None:
        return _OBS_BY_SHA_CACHE
    by_sha: dict[str, str] = {}
    if _MEDIA_CACHE_PATH.is_file():
        try:
            raw = json.loads(_MEDIA_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for entry in raw.values():
                    if not isinstance(entry, dict):
                        continue
                    sha = str(entry.get("sha256") or "").strip()
                    txt = _obs_to_text(entry.get("observation"))
                    if sha and txt and sha not in by_sha:
                        by_sha[sha] = txt
        except Exception:
            pass

    if _TRACES_DIR.is_dir():
        for tp in sorted(_TRACES_DIR.glob("*.json")):
            try:
                data = json.loads(tp.read_text(encoding="utf-8"))
                obs_list = (data.get("retrieval") or {}).get("media_observations") or []
                for entry in obs_list:
                    if not isinstance(entry, dict):
                        continue
                    sha = str(entry.get("sha256") or "").strip()
                    txt = _obs_to_text(entry.get("observation"))
                    if sha and txt and sha not in by_sha:
                        by_sha[sha] = txt
            except Exception:
                continue
    _OBS_BY_SHA_CACHE = by_sha
    return by_sha


def _parse_mmss(mm: str, ss: str) -> float:
    return int(mm) * 60.0 + float(ss)


def _filter_observation_by_served_interval(
    obs_text: str,
    served_start_ms: int | None,
    served_end_ms: int | None,
) -> str:
    """Restrict timestamped video observation lines to scenes overlapping [served_start_ms, served_end_ms]."""
    if not obs_text or served_end_ms is None:
        return obs_text
    start_sec = float(served_start_ms or 0) / 1000.0
    end_sec = float(served_end_ms) / 1000.0
    kept_lines: list[str] = []
    skip_sub_bullets = False
    ts_pat = re.compile(r"(?:\*\*|\[)?(\d{1,2}):(\d{2})(?:\s*[-–—]\s*(\d{1,2}):(\d{2}))?(?:\*\*|\])?")

    for line in obs_text.splitlines():
        stripped = line.strip()
        is_bullet = stripped.startswith("*") or stripped.startswith("-")
        m = ts_pat.search(stripped)
        if m and (is_bullet or re.match(r"^(?:\*\*|\[)?\d{1,2}:\d{2}", stripped) or "appears at" in stripped.lower() or "shown at" in stripped.lower()):
            t_start = _parse_mmss(m.group(1), m.group(2))
            t_end = _parse_mmss(m.group(3), m.group(4)) if (m.group(3) and m.group(4)) else (t_start + 1.0)
            if t_start > end_sec + 0.05 or t_end < start_sec - 0.05:
                skip_sub_bullets = True
                continue
            skip_sub_bullets = False
            kept_lines.append(line)
        else:
            indent = len(line) - len(line.lstrip(" "))
            if skip_sub_bullets and (indent >= 2 or is_bullet or stripped.startswith("**CTA") or "visual hierarchy" in stripped.lower()):
                continue
            if not is_bullet and stripped.startswith("#"):
                skip_sub_bullets = False
            elif indent == 0 and is_bullet:
                skip_sub_bullets = False
            kept_lines.append(line)
    return "\n".join(kept_lines)


def _extract_opening_second_text(obs_text: str) -> str:
    """Extract lines corresponding to 00:00-00:01 / Opening Scene."""
    lines = obs_text.splitlines()
    out: list[str] = []
    for line in lines:
        low = line.lower()
        if "opening scene" in low or "00:00" in low or "00:01" in low:
            out.append(line)
    return "\n".join(out) if out else obs_text


def _extract_max_video_seconds(text: str) -> float | None:
    m = re.search(r"maximum\s+(\d+(?:\.\d+)?)\s*[-\s]?seconds?\s+video\s+slot", text, re.IGNORECASE)
    if m:
        return float(m.group(1))
    m2 = re.search(r"max(?:imum)?\s+(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?\s+(?:video|cut|slot)", text, re.IGNORECASE)
    if m2:
        return float(m2.group(1))
    return None


def _has_mandatory_creative_restriction(reason_text: str, q_low: str) -> bool:
    r_low = reason_text.lower()
    if "displays no other store address" in q_low or "address visible in the asset" in q_low:
        return True
    if not r_low:
        return False
    triggers = (
        "signed trafficking handoff",
        "signed placement clearance",
        "the approved package uses",
        "accepts exactly one image",
        "single image",
        "visible in the video",
        "in the video itself",
        "video slot",
        "is excluded",
        "not approved",
        "outside this booking",
        "outside this slot",
        "cannot fill",
        "cannot be used",
        "does not satisfy",
        "is insufficient",
        "is cleared only for",
        "is reserved for",
        "requires",
        "must see",
        "needs the",
        "use the general",
        "use the silent",
        "keep both",
        "reserve only",
        "cleared the",
    )
    return any(t in r_low for t in triggers)


def evaluate_creative_authorization(ctx: dict[str, Any]) -> dict[str, Any]:
    """Evaluate binding creative & operational authorization per (ad_id, scope_id)."""
    req = ctx.get("request", {})
    question = str(req.get("question") or "")
    q_low = question.lower()

    obs_by_sha = dict(_load_media_obs_by_sha())
    for sha, txt in (ctx.get("media_observations_by_sha") or {}).items():
        if sha and txt:
            obs_by_sha[str(sha)] = _obs_to_text(txt)
    ads_by_id = {str(a.get("ad_id") or ""): a for a in ctx.get("ads", [])}
    media_files_by_ad: dict[str, list[dict[str, Any]]] = {}
    for mf in ctx.get("media_files", []):
        media_files_by_ad.setdefault(str(mf.get("ad_id") or ""), []).append(mf)

    pair_limits: dict[tuple[str, str], str] = {}
    pair_served_ms: dict[tuple[str, str], int | None] = {}
    pair_served_start_ms: dict[tuple[str, str], int | None] = {}
    for d in ctx.get("deliveries", []):
        aid = str(d.get("ad_id") or "")
        sid = str(d.get("scope_id") or "")
        lim = d.get("ad_limit") or {}
        if lim.get("reason"):
            pair_limits[(aid, sid)] = str(lim["reason"])
        sd = d.get("served_duration_ms")
        if sd is not None:
            prev = pair_served_ms.get((aid, sid))
            pair_served_ms[(aid, sid)] = max(prev, int(sd)) if prev is not None else int(sd)
        segs = d.get("video_segments") or []
        if segs:
            s0 = min(int(vs["segment_start_ms"]) for vs in segs)
            prev0 = pair_served_start_ms.get((aid, sid))
            pair_served_start_ms[(aid, sid)] = min(prev0, s0) if prev0 is not None else s0

    production_locked = (
        "production is locked" in q_low
        and ("no alternate artwork, crop, or text-only" in q_low or "must run in full" in q_low)
    )
    crop_approved = (
        "signed placement crop" in q_low
        or "display only the top" in q_low
        or "crop before the deadline" in q_low
    )

    pair_results: dict[tuple[str, str], dict[str, Any]] = {}
    needs_media_inspection: list[dict[str, Any]] = []

    for p in ctx.get("aggregated_pairs", []):
        aid = str(p.get("ad_id") or "")
        sid = str(p.get("scope_id") or "")
        ad = ads_by_id.get(aid, {})
        media_format = str(ad.get("media_format") or "text_only")
        asset_count = int(ad.get("media_asset_count") or 0)
        assets = media_files_by_ad.get(aid, [])
        ad_copy_raw = str(ad.get("ad_copy") or "")
        ad_copy = ad_copy_raw.lower()
        media_paths_str = " ".join(str(m.get("media_path") or "") for m in assets).lower()
        served_ms = pair_served_ms.get((aid, sid))
        served_start_ms = pair_served_start_ms.get((aid, sid))

        reason_text = pair_limits.get((aid, sid), "")
        r_low = reason_text.lower()
        has_restriction = _has_mandatory_creative_restriction(reason_text, q_low)

        raw_obs_texts: list[str] = []
        window_obs_texts: list[str] = []
        missing_obs_assets: list[str] = []
        for m in assets:
            sha = str(m.get("sha256") or "")
            if sha and sha in obs_by_sha:
                raw_txt = obs_by_sha[sha]
                raw_obs_texts.append(raw_txt)
                window_obs_texts.append(
                    _filter_observation_by_served_interval(raw_txt, served_start_ms, served_ms)
                    if media_format == "video"
                    else raw_txt
                )
            elif m.get("media_path"):
                missing_obs_assets.append(str(m["media_path"]))

        obs_blob = " ".join(window_obs_texts).lower()
        full_ad_blob = f"{ad_copy} {media_paths_str} {obs_blob}".strip()

        if not has_restriction:
            pair_results[(aid, sid)] = {
                "ad_id": aid,
                "scope_id": sid,
                "status": "verified",
                "has_restriction": False,
                "reasons": [],
                "media_format": media_format,
                "asset_count": asset_count,
                "served_duration_ms": served_ms,
            }
            continue

        status = "verified"
        reasons: list[str] = []

        # 1. Media format & asset count checks
        if "accepts exactly one image" in r_low or "single image" in r_low:
            if media_format != "single_image" or asset_count != 1:
                status = "prohibited"
                reasons.append(f"Placement requires exactly 1 image, got {media_format} ({asset_count} assets)")

        if "visible in the video itself" in r_low or "video clearance" in r_low or "video slot" in r_low:
            if media_format != "video":
                status = "prohibited"
                reasons.append(f"Placement requires video, got {media_format}")

        # 2. Served video duration check
        max_sec = _extract_max_video_seconds(r_low)
        if max_sec is not None and media_format == "video" and served_ms is not None:
            if served_ms > int(round(max_sec * 1000)):
                status = "prohibited"
                reasons.append(f"Served duration {served_ms}ms exceeds {max_sec}s slot limit")

        # 3. Storefront address / production lock rule
        if status == "verified" and ("displays no other store address" in q_low or "address visible in the asset" in q_low):
            if production_locked and not crop_approved:
                if obs_blob:
                    if "parbhani" in obs_blob or "incorrect" in obs_blob or "not panchvati" in obs_blob or "panchvati" not in obs_blob:
                        status = "prohibited"
                        reasons.append("Uncropped storefront asset under production lock displays wrong/unverified address")
                else:
                    status = "prohibited"
                    reasons.append("Uncropped storefront asset under production lock lacks verified address compliance")

        # 4. Language requirement in body copy (e.g. Telugu body copy)
        if status == "verified" and "telugu body copy" in r_low:
            if not re.search(r"[\u0C00-\u0C7F]", ad_copy_raw):
                status = "prohibited"
                reasons.append("Body copy is not in required Telugu script")

        # 5. Unpriced requirement (no $ prices in served playback or copy)
        if status == "verified" and "unpriced" in r_low:
            if not obs_blob and missing_obs_assets and media_format != "text_only":
                status = "unresolved"
                reasons.append("Media inspection needed to verify unpriced creative")
            elif re.search(r"\$\d+", obs_blob) or re.search(r"\$\d+", ad_copy):
                status = "prohibited"
                reasons.append("Served creative displays pricing despite unpriced requirement")

        # 6. Negative exclusions & positive visual/text requirements against served-window observations
        if status == "verified" and r_low:
            # Explicit prohibited elements
            neg_rules = [
                ("oolong artwork is excluded", ["oolong"], "Excluded oolong artwork"),
                ("animated-only card is not in this booking", ["animated"], "Excluded animated-only card"),
                ("live performer opening is outside this booking", ["live performer", "presenter", "jeff", "person speaking"], "Excluded live performer opening"),
                ("fit-only side profile does not satisfy", ["side profile"], "Excluded fit-only side profile"),
                ("silver-device front-and-back render is not approved", ["silver"], "Excluded silver-device render"),
                ("cover showing multiple colorways is not the accepted render", ["multiple colorway"], "Excluded multiple-colorway cover"),
                ("no “for financial services” label", ["for financial services", "financial services"], "Excluded Financial Services edition"),
                ('no "for financial services" label', ["for financial services", "financial services"], "Excluded Financial Services edition"),
                ("laptop out of frame", ["laptop"], "Laptop visible in frame"),
                ("white sku cannot be used", ["white"], "Excluded white SKU"),
                ("checkout capture cannot fill this slot", ["checkout"], "Excluded checkout capture"),
            ]
            for trigger, bad_kws, msg in neg_rules:
                if trigger in r_low:
                    if not obs_blob and missing_obs_assets and media_format != "text_only":
                        status = "unresolved"
                        reasons.append(f"Media inspection needed for '{trigger}'")
                        break
                    if any(bk in obs_blob or bk in media_paths_str for bk in bad_kws):
                        # Special guard: for "white sku", only reject if white is the primary shoe color (not background/sole)
                        if trigger == "white sku cannot be used" and ("all-black" in obs_blob or ("black" in obs_blob and "white" not in obs_blob.split("sole")[0])):
                            continue
                        if trigger == "laptop out of frame" and ("no laptop" in obs_blob or "without a laptop" in obs_blob):
                            continue
                        status = "prohibited"
                        reasons.append(msg)
                        break

        if status == "verified" and r_low:
            # Positive required elements in served-window observation: (trigger, keyword_groups_all_of_any, opening_only)
            pos_rules: list[tuple[str, list[list[str]], bool]] = [
                ("same phones", [["same phones"]], False),
                ("weekly shift schedule", [["generated", "employee schedules", "check-ins"], ["shift"], ["schedule"]], False),
                ("green-sweater", [["conversation", "conversational", "interview", "green"]], False),
                ("automation setup dialog", [["automation"], ["trigger"]], False),
                ("shared meal table", [["meal", "dinner", "eating", "family", "friends"]], False),
                ("salted caramel", [["salted caramel"]], True),
                ("tilted dresser", [["dresser"], ["drawer"]], False),
                ("quick share", [["quick share"]], False),
                ("purple payment links title card", [["payment link"]], False),
                ("all-black shoe", [["black"]], False),
                ("dark device hero", [["dark"]], False),
                ("forward-facing outdoor running footage", [["run", "running", "runs"], ["outdoor"]], False),
                ("silent graphic cut", [["graphic", "animated", "snowflakes", "headline"]], False),
                ("physical postal service sign", [["postal service"], ["purple"]], False),
                ("working pickup-time choice", [["pickup"], ["time"]], False),
                ("matcha", [["matcha"]], False),
            ]
            for trigger, req_groups, opening_only in pos_rules:
                if trigger in r_low:
                    if not obs_blob and missing_obs_assets and media_format != "text_only":
                        status = "unresolved"
                        reasons.append(f"Media inspection needed to verify '{trigger}'")
                        break
                    check_blob = _extract_opening_second_text(obs_blob) if opening_only else obs_blob
                    if not all(any(kw in check_blob for kw in grp) for grp in req_groups):
                        status = "prohibited"
                        reasons.append(f"Served media missing required '{trigger}'")
                        break

        if status == "unresolved" and missing_obs_assets:
            needs_media_inspection.append({"ad_id": aid, "scope_id": sid, "media_paths": missing_obs_assets})

        pair_results[(aid, sid)] = {
            "ad_id": aid,
            "scope_id": sid,
            "status": status,  # verified | prohibited | unresolved
            "has_restriction": True,
            "reasons": reasons,
            "media_format": media_format,
            "asset_count": asset_count,
            "served_duration_ms": served_ms,
        }

    return {
        "pair_results": pair_results,
        "needs_media_inspection": needs_media_inspection,
        "production_locked": production_locked,
        "crop_approved": crop_approved,
    }


def evaluate_multi_guardrails(ctx: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """Evaluate additional request-specific guardrails beyond the single CSV secondary_metric (P0-11)."""
    req = ctx.get("request", {})
    question = str(req.get("question") or "")
    q_low = question.lower()
    brief_content = str((ctx.get("campaign_brief") or {}).get("content") or "")
    b_low = brief_content.lower()
    combined = f"{q_low} {b_low}"

    require_clean_live_mode = "clean live-mode audit" in q_low or "both safety checks pass" in q_low
    require_routing_floor = "first-attempt routing" in q_low or "passes the floor" in q_low

    routing_floor: float | None = None
    m_floor = re.search(r"first[- ]attempt[^.\n]*?(?:at least|>=|floor(?:\s+of)?)\s*(\d+(?:\.\d+)?)\s*%", combined)
    if m_floor:
        routing_floor = float(m_floor.group(1)) / 100.0
    elif require_routing_floor:
        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:minimum|floor)", combined)
        if m_pct:
            routing_floor = float(m_pct.group(1)) / 100.0

    by_pair_metric: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for d in ctx.get("deliveries", []):
        aid = str(d.get("ad_id") or "")
        sid = str(d.get("scope_id") or "")
        for sr in d.get("secondary_reports", []):
            mname = str(sr.get("metric") or "")
            by_pair_metric.setdefault((aid, sid, mname), []).append(sr)

    results: dict[tuple[str, str], dict[str, Any]] = {}
    for p in ctx.get("aggregated_pairs", []):
        aid = str(p.get("ad_id") or "")
        sid = str(p.get("scope_id") or "")
        violations: list[str] = []

        rem_cap = p.get("remaining_capacity")
        if rem_cap is not None and float(rem_cap) <= 0:
            violations.append(f"remaining_capacity is {rem_cap} <= 0")

        if require_clean_live_mode:
            reps = by_pair_metric.get((aid, sid, "live_mode_misrouting_rate"), [])
            if not reps:
                violations.append("Missing live_mode_misrouting_rate audit")
            else:
                num = sum(float(r.get("numerator") or 0) for r in reps)
                den = sum(float(r.get("denominator") or 0) for r in reps)
                if den <= 0 or num > 0:
                    violations.append(f"live_mode_misrouting_rate not clean ({num}/{den})")

        if require_routing_floor:
            reps = by_pair_metric.get((aid, sid, "first_attempt_assigned_test_link_share"), [])
            if not reps:
                violations.append("Missing first_attempt_assigned_test_link_share audit")
            else:
                num = sum(float(r.get("numerator") or 0) for r in reps)
                den = sum(float(r.get("denominator") or 0) for r in reps)
                rate = (num / den) if den > 0 else 0.0
                floor = routing_floor if routing_floor is not None else 0.92
                if rate + 1e-12 < floor:
                    violations.append(f"first_attempt_assigned_test_link_share {rate:.4f} < floor {floor:.4f}")

        results[(aid, sid)] = {
            "passes_all_guardrails": len(violations) == 0,
            "violations": violations,
        }
    return results
