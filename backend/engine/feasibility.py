"""Deterministic bounded-uncertainty and experiment feasibility calculations (P0-5, P0-6)."""

from __future__ import annotations

import datetime as _dt
import math
import re
from typing import Any

_WORD_NUMS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}

_MONTHS: dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


def _to_int(tok: str) -> int | None:
    s = tok.strip().lower()
    if s in _WORD_NUMS:
        return _WORD_NUMS[s]
    try:
        return int(s)
    except ValueError:
        return None


def _parse_date(text: str, default_year: int) -> _dt.date | None:
    s = text.strip()
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", s)
    if m_iso:
        try:
            return _dt.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_md = re.search(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December|"
        r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,\s*(\d{4}))?\b",
        s,
        re.IGNORECASE,
    )
    if m_md:
        mon = _MONTHS.get(m_md.group(1).lower())
        day = int(m_md.group(2))
        yr = int(m_md.group(3)) if m_md.group(3) else default_year
        if mon:
            try:
                return _dt.date(yr, mon, day)
            except ValueError:
                return None
    return None


def evaluate_bounded_uncertainty(ctx: dict[str, Any]) -> dict[str, Any]:
    """Evaluate bounded-uncertainty secondary compliance from request/evidence (P0-5)."""
    req = ctx.get("request", {})
    question = str(req.get("question") or "")
    q_low = question.lower()
    reasons = " ".join(
        str((d.get("ad_limit") or {}).get("reason") or "")
        for d in ctx.get("deliveries", [])
        if d.get("ad_limit")
    )
    combined = f"{question} {reasons}"
    c_low = combined.lower()

    # Check if explicit bounded-uncertainty cohort math is present
    denom_m = re.search(r"fixed\s+(\d+)[-\s]\w+\s+cohort|denominator\s+stays\s+(\d+)", c_low)
    adj_m = re.search(r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:have\s+been|are)\s+adjudicated", c_low)
    unres_m = re.search(r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:are\s+)?unresolved", c_low)
    adv_m = re.search(r"records?\s+(\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:adverse|misroute|failure|error|complaint|defect)s?", c_low)
    if not adv_m:
        adv_m = re.search(r"(\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten)\s+misroutes?\s+among", c_low)

    if not (denom_m and unres_m and adv_m):
        return {"has_bounded_uncertainty": False}

    denominator = int(denom_m.group(1) or denom_m.group(2))
    adjudicated = _to_int(adj_m.group(1)) if adj_m else None
    unresolved = _to_int(unres_m.group(1)) or 0
    observed_adverse = _to_int(adv_m.group(1))
    if observed_adverse is None or denominator <= 0:
        return {"has_bounded_uncertainty": False}

    max_per_unres = 1
    m_per = re.search(r"each\s+unresolved\s+\w+\s+can\s+add\s+at\s+most\s+(\d+|one|two|three)\s+", c_low)
    if m_per:
        val = _to_int(m_per.group(1))
        if val is not None:
            max_per_unres = val

    # Limit from request or text
    limit_val: float | None = None
    raw_lim = req.get("secondary_limit")
    if raw_lim not in (None, "", "null"):
        try:
            limit_val = float(raw_lim)
        except (TypeError, ValueError):
            limit_val = None
    if limit_val is None:
        m_lim = re.search(r"(\d+(?:\.\d+)?)\s*%\s*limit", c_low)
        if m_lim:
            limit_val = float(m_lim.group(1)) / 100.0

    worst_adverse = observed_adverse + unresolved * max_per_unres
    best_case_rate = observed_adverse / denominator
    worst_case_rate = worst_adverse / denominator

    inclusive = True
    if "strictly below" in c_low or "less than" in c_low:
        if "at or below" not in c_low and "or less" not in c_low:
            inclusive = False
    op = "<=" if inclusive else "<"

    worst_case_passes = False
    max_additional_tolerable = 0
    if limit_val is not None:
        if inclusive:
            worst_case_passes = worst_case_rate <= limit_val + 1e-12
            max_total_adverse = int(math.floor(limit_val * denominator + 1e-12))
        else:
            worst_case_passes = worst_case_rate < limit_val - 1e-12
            max_total_adverse = int(math.ceil(limit_val * denominator - 1e-12)) - 1
        max_additional_tolerable = max(0, max_total_adverse - observed_adverse)

    # Identify target language / variant if named in the worst-case requirement sentence
    target_language = None
    m_lang = re.search(r"require\s+the\s+([a-z]+)\s+variant", c_low)
    if m_lang:
        target_language = m_lang.group(1).strip().lower()
    elif "spanish" in q_low and "routing audit for the spanish" in q_low:
        target_language = "spanish"

    explicit_auth = bool(
        worst_case_passes
        and ("worst-case rate" in c_low or "worst case rate" in c_low)
        and ("before spending today" in c_low or "for today" in c_low or "authorization" in c_low)
    )

    return {
        "has_bounded_uncertainty": True,
        "denominator": denominator,
        "adjudicated": adjudicated,
        "unresolved": unresolved,
        "observed_adverse": observed_adverse,
        "max_per_unresolved": max_per_unres,
        "best_case_rate": round(best_case_rate, 6),
        "worst_case_rate": round(worst_case_rate, 6),
        "max_additional_tolerable": max_additional_tolerable,
        "limit": limit_val,
        "operator": op,
        "worst_case_passes": worst_case_passes,
        "target_language": target_language,
        "authorized": explicit_auth,
    }


def _extract_deadline(question: str, default_year: int) -> _dt.date | None:
    patterns = [
        r"(?:report|settle|result|readout|review\s+is\s+on|by\s+the)\s+(?:by\s+)?([A-Za-z]+\s+\d{1,2}(?:,\s*\d{4})?|\d{4}-\d{2}-\d{2})",
        r"([A-Za-z]+\s+\d{1,2}(?:,\s*\d{4})?|\d{4}-\d{2}-\d{2})\s+(?:result\s+)?deadline",
        r"\bby\s+(?:the\s+)?([A-Za-z]+\s+\d{1,2}(?:,\s*\d{4})?|\d{4}-\d{2}-\d{2})\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, question, re.IGNORECASE):
            d = _parse_date(m.group(1), default_year)
            if d is not None:
                return d
    return None


def _parse_slot_sentence(
    name: str,
    text: str,
    start_date: _dt.date | None,
    review_days: int | None,
    deadline: _dt.date | None,
) -> dict[str, Any] | None:
    low = text.lower()
    cost_total: float | None = None
    per_arm_cost: float | None = None
    setup_fee: float = 0.0

    m_tot = re.search(r"costs?\s+\$(\d+(?:\.\d+)?)\s+total", low)
    if m_tot:
        cost_total = float(m_tot.group(1))
    else:
        m_arm = re.search(r"(?:media(?:\s+floor)?\s+is|floor\s+is)\s+\$(\d+(?:\.\d+)?)\s+(?:for\s+)?(?:each|per)\s+arm", low)
        if m_arm:
            per_arm_cost = float(m_arm.group(1))
        m_setup = re.search(r"setup\s+is\s+\$(\d+(?:\.\d+)?)\s+once", low)
        if m_setup:
            setup_fee = float(m_setup.group(1))
        if per_arm_cost is not None:
            cost_total = round(per_arm_cost * 2.0 + setup_fee, 2)

    m_req = re.search(
        r"(?:needs?|must\s+book|takes?)\s+(\d+)\s+(?:(?:distinct|unique|assigned|eligible)\s+)*(?:(?:recipients?|users?|people|participants?)(?:\s+per\s+arm)?|per\s+arm)",
        low,
    )
    m_avail = re.search(
        r"(?:has|with)\s+(\d+)\s+(?:approved\s+)?(?:unique\s+)?(?:users?\s+|people\s+|participants?\s+)?available(?:\s+per\s+arm)?|(\d+)\s+approved\s+unique\s+users?\s+per\s+arm",
        low,
    )
    m_cap = re.search(
        r"(?:(?:delivers?|can\s+deliver|assigned|room\s+to\s+assign)\s+(\d+)\s+(?:per\s+arm\s+)?(?:per\s+day|each\s+day)|(\d+)\s+assigned\s+per\s+arm\s+(?:per\s+day|each\s+day))",
        low,
    )

    req_n = int(m_req.group(1)) if m_req else None
    avail_n = int(m_avail.group(1) or m_avail.group(2)) if m_avail else None
    cap_n = int(m_cap.group(1) or m_cap.group(2)) if m_cap else None

    if cost_total is None and req_n is None and cap_n is None:
        return None

    delivery_days: int | None = None
    if req_n is not None and cap_n is not None and cap_n > 0:
        delivery_days = int(math.ceil(req_n / cap_n))

    result_date: _dt.date | None = None
    if start_date is not None and delivery_days is not None and review_days is not None:
        result_date = start_date + _dt.timedelta(days=delivery_days + review_days)

    fits_inventory: bool | None = None
    if req_n is not None and avail_n is not None:
        fits_inventory = avail_n >= req_n

    fits_deadline: bool | None = None
    if result_date is not None and deadline is not None:
        fits_deadline = result_date <= deadline

    is_feasible = (fits_inventory is not False) and (fits_deadline is not False)

    return {
        "slot_name": name,
        "total_cost_usd": cost_total,
        "per_arm_cost_usd": per_arm_cost,
        "setup_fee_usd": setup_fee,
        "required_per_arm": req_n,
        "available_per_arm": avail_n,
        "daily_capacity_per_arm": cap_n,
        "delivery_days": delivery_days,
        "review_days": review_days,
        "start_date": start_date.isoformat() if start_date else None,
        "result_date": result_date.isoformat() if result_date else None,
        "deadline_date": deadline.isoformat() if deadline else None,
        "fits_inventory": fits_inventory,
        "fits_deadline": fits_deadline,
        "is_feasible": is_feasible,
    }


def evaluate_experiment_feasibility(
    ctx: dict[str, Any],
    available_budget_usd: float | None = None,
) -> dict[str, Any]:
    """Deterministically evaluate signed day-zero experiment timing, inventory, and cost (P0-6)."""
    req = ctx.get("request", {})
    question = str(req.get("question") or "")
    as_of_str = str(req.get("as_of") or "2026-01-01")
    try:
        default_year = int(as_of_str[:4])
    except ValueError:
        default_year = 2026

    deadline = _extract_deadline(question, default_year)

    # Collect signed test terms from cutoff-valid ad_limit reasons
    reasons: list[tuple[str, str]] = []
    seen_r: set[str] = set()
    for d in ctx.get("deliveries", []):
        lim = d.get("ad_limit") or {}
        r = str(lim.get("reason") or "").strip()
        if r and r not in seen_r:
            seen_r.add(r)
            reasons.append((str(lim.get("limit_id") or d.get("delivery_id") or ""), r))

    all_text = " ".join(r for _, r in reasons)
    if not all_text:
        return {"has_signed_test_terms": False, "slots": [], "recommended_slot": None}

    # Review days
    review_days: int | None = None
    m_rev = re.search(r"allow\s+(\d+|one|two|three|four|five)\s+(?:more\s+)?days?\s+after\s+delivery", all_text, re.IGNORECASE)
    if m_rev:
        review_days = _to_int(m_rev.group(1))

    # Start / clearance date
    start_date: _dt.date | None = None
    for pat in [
        r"(?:talent\s+clearance[^.]*?begins|start(?:s)?|test\s+slot\s+is)\s+([A-Za-z]+\s+\d{1,2}(?:,\s*\d{4})?|\d{4}-\d{2}-\d{2})",
    ]:
        m_st = re.search(pat, all_text, re.IGNORECASE)
        if m_st:
            start_date = _parse_date(m_st.group(1), default_year)
            if start_date is not None:
                break

    slots: list[dict[str, Any]] = []
    # Check multi-slot sentences (e.g. Standard ... Accelerated ...)
    m_std = re.search(r"\b(Standard\b[^.]+)", all_text)
    m_acc = re.search(r"\b(Accelerated\b[^.]+)", all_text)
    if m_std or m_acc:
        for sname, m_obj in [("Standard", m_std), ("Accelerated", m_acc)]:
            if m_obj:
                parsed = _parse_slot_sentence(sname, m_obj.group(1), start_date, review_days, deadline)
                if parsed:
                    slots.append(parsed)
    else:
        # Single slot
        parsed = _parse_slot_sentence("default", all_text, start_date, review_days, deadline)
        if parsed and (parsed.get("total_cost_usd") is not None or parsed.get("delivery_days") is not None):
            slots.append(parsed)

    if not slots:
        return {"has_signed_test_terms": False, "slots": [], "recommended_slot": None}

    for sl in slots:
        cost = sl.get("total_cost_usd")
        if available_budget_usd is not None and cost is not None:
            sl["fits_budget"] = round(float(available_budget_usd), 2) + 1e-9 >= float(cost)
        else:
            sl["fits_budget"] = None

    feasible_slots = [sl for sl in slots if sl.get("is_feasible")]
    recommended: dict[str, Any] | None = None
    if feasible_slots:
        q_low = question.lower()
        if "largest feasible" in q_low or "larger sample" in q_low:
            recommended = max(
                feasible_slots,
                key=lambda s: (s.get("required_per_arm") or 0, -(s.get("total_cost_usd") or 0.0)),
            )
        else:
            recommended = feasible_slots[0]

    mutually_exclusive = "mutually exclusive" in all_text.lower()
    return {
        "has_signed_test_terms": True,
        "mutually_exclusive": mutually_exclusive,
        "deadline_date": deadline.isoformat() if deadline else None,
        "start_date": start_date.isoformat() if start_date else None,
        "review_days": review_days,
        "slots": slots,
        "feasible_slots": [s["slot_name"] for s in feasible_slots],
        "recommended_slot": recommended,
        "source_ids": [sid for sid, _ in reasons if sid],
    }
