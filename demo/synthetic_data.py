"""Original synthetic marketing campaign dataset for AdAstra demo mode.

Covers all major business scenarios:
- Cost per outcome, maximum confirmed outcomes, and net economic value
- Negative net value filtering
- Individual and shared spending caps
- Indivisible bookings
- Cutoff-aware evidence retrieval (including post-cutoff records)
- Missing evidence and pending secondary reports
- Bounded uncertainty cohort adjudication
- Creative restrictions and fixture-based creative observations
- Completed and proposed A/B comparisons
"""

from __future__ import annotations

import hashlib
from typing import Any


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def build_synthetic_dataset() -> dict[str, Any]:
    """Return a complete, self-contained synthetic dataset."""
    campaigns: list[dict[str, Any]] = [
        {
            "campaign_id": "camp_demo_01",
            "title": "Aurora Cloud Launch Q4",
            "objective": "cost_per_outcome",
            "success_event": "qualifying_order",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 2.0,
            "brief_content": (
                "# Aurora Cloud Launch Q4 (`camp_demo_01`)\n\n"
                "Target enterprise developers in North America.\n"
                "Policy update: shared cap covers ad_101 and ad_102 together.\n"
                "The shared cap published and effective on 2026-10-10 is $350.\n"
            ),
            "status": "active",
        },
        {
            "campaign_id": "camp_demo_02",
            "title": "Vanguard Fintech Rewards",
            "objective": "net_value",
            "success_event": "funded_account",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 1.5,
            "brief_content": (
                "# Vanguard Fintech Rewards (`camp_demo_02`)\n\n"
                "Each funded_account contributes $45.00 gross before $10.00 incentive cost.\n"
                "Only fund placements with positive net value.\n"
            ),
            "status": "active",
        },
        {
            "campaign_id": "camp_demo_03",
            "title": "Solstice Wellness Trial",
            "objective": "max_confirmed_outcomes",
            "success_event": "trial_signup",
            "secondary_metric": "misroute_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 5.0,
            "brief_content": (
                "# Solstice Wellness Trial (`camp_demo_03`)\n\n"
                "Bilingual wellness trial acquisition with strict experiment and cohort adjudication.\n"
            ),
            "status": "active",
        },
        {
            "campaign_id": "camp_demo_04",
            "title": "Nebula Retail Holiday",
            "objective": "cost_per_outcome",
            "success_event": "qualifying_order",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 2.0,
            "brief_content": (
                "# Nebula Retail Holiday (`camp_demo_04`)\n\n"
                "Creative compliance requires verified pricing disclaimers; unverified 90% off claims are prohibited.\n"
            ),
            "status": "active",
        },
        {
            "campaign_id": "camp_demo_05",
            "title": "Vanguard Indivisible Sponsorship",
            "objective": "net_value",
            "success_event": "funded_account",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 1.5,
            "brief_content": (
                "# Vanguard Indivisible Sponsorship (`camp_demo_05`)\n\n"
                "Full-block indivisible sponsorship placement.\n"
            ),
            "status": "active",
        },
    ]

    scopes: list[dict[str, Any]] = [
        {
            "scope_id": "scope_101",
            "campaign_id": "camp_demo_01",
            "country": "US",
            "region": "North America",
            "platform": "Search",
            "audience": "DevOps Leads",
            "language": "English",
            "eligible": True,
            "max_spend_usd": 400.0,
        },
        {
            "scope_id": "scope_102",
            "campaign_id": "camp_demo_01",
            "country": "CA",
            "region": "North America",
            "platform": "Social",
            "audience": "Backend Engineers",
            "language": "English",
            "eligible": True,
            "max_spend_usd": 250.0,
        },
        {
            "scope_id": "scope_103",
            "campaign_id": "camp_demo_01",
            "country": "EU",
            "region": "EMEA",
            "platform": "Display",
            "audience": "Legacy Ops",
            "language": "English",
            "eligible": False,
            "max_spend_usd": 200.0,
        },
        {
            "scope_id": "scope_201",
            "campaign_id": "camp_demo_02",
            "country": "US",
            "region": "North America",
            "platform": "Social",
            "audience": "Prime Savers",
            "language": "English",
            "eligible": True,
            "max_spend_usd": 600.0,
        },
        {
            "scope_id": "scope_202",
            "campaign_id": "camp_demo_05",
            "country": "US",
            "region": "North America",
            "platform": "ConnectedTV",
            "audience": "High Net Worth",
            "language": "English",
            "eligible": True,
            "max_spend_usd": 500.0,
        },
        {
            "scope_id": "scope_301",
            "campaign_id": "camp_demo_03",
            "country": "US",
            "region": "Southwest",
            "platform": "Social",
            "audience": "Spanish Wellness",
            "language": "Spanish",
            "eligible": True,
            "max_spend_usd": 400.0,
        },
        {
            "scope_id": "scope_302",
            "campaign_id": "camp_demo_03",
            "country": "US",
            "region": "National",
            "platform": "Search",
            "audience": "General Wellness",
            "language": "English",
            "eligible": True,
            "max_spend_usd": 400.0,
        },
        {
            "scope_id": "scope_401",
            "campaign_id": "camp_demo_04",
            "country": "US",
            "region": "National",
            "platform": "Video",
            "audience": "Holiday Shoppers",
            "language": "English",
            "eligible": True,
            "max_spend_usd": 500.0,
        },
    ]

    sha_401 = _sha("ad_401:demo/creatives/nebula_unverified.mp4")
    sha_402 = _sha("ad_402:demo/creatives/nebula_verified.png")
    sha_101 = _sha("ad_101:demo/creatives/aurora_search.png")

    ads: list[dict[str, Any]] = [
        {
            "ad_id": "ad_101",
            "campaign_id": "camp_demo_01",
            "ad_source": "primary",
            "headline": "Deploy Kubernetes in 60 Seconds",
            "ad_copy": "Zero-ops cloud clusters with SOC2 compliance.",
            "media_format": "single_image",
            "media_paths": ["demo/creatives/aurora_search.png"],
            "media_sha256": sha_101,
            "media_asset_count": 1,
        },
        {
            "ad_id": "ad_102",
            "campaign_id": "camp_demo_01",
            "ad_source": "primary",
            "headline": "Cut Cloud Spend 30%",
            "ad_copy": "Automated rightsizing for engineering teams.",
            "media_format": "text_only",
            "media_paths": [],
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_103",
            "campaign_id": "camp_demo_01",
            "ad_source": "secondary",
            "headline": "Enterprise Migration Guide",
            "ad_copy": "Download the Aurora Cloud migration blueprint.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_201",
            "campaign_id": "camp_demo_02",
            "ad_source": "primary",
            "headline": "Earn 4.5% APY on Vanguard Cash",
            "ad_copy": "Open a funded account in 3 minutes.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_202",
            "campaign_id": "camp_demo_02",
            "ad_source": "primary",
            "headline": "Premium Metal Card Offer",
            "ad_copy": "High acquisition cost test creative.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_203",
            "campaign_id": "camp_demo_05",
            "ad_source": "partner",
            "headline": "ConnectedTV Sponsorship Block",
            "ad_copy": "Full-block indivisible sponsorship placement.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_301",
            "campaign_id": "camp_demo_03",
            "ad_source": "primary",
            "headline": "Prueba Solstice Gratis 14 Dias",
            "ad_copy": "Prueba personalizada de bienestar en espanol.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_302",
            "campaign_id": "camp_demo_03",
            "ad_source": "primary",
            "headline": "14-Day Solstice Trial",
            "ad_copy": "Guided recovery and sleep coaching.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_303",
            "campaign_id": "camp_demo_03",
            "ad_source": "secondary",
            "headline": "Solstice Unmeasured Variant",
            "ad_copy": "Variant with missing outcome evidence.",
            "media_format": "text_only",
            "media_asset_count": 0,
        },
        {
            "ad_id": "ad_401",
            "campaign_id": "camp_demo_04",
            "ad_source": "primary",
            "headline": "90% Off Everything Today Only!",
            "ad_copy": "Flash holiday blowout.",
            "media_format": "video",
            "media_paths": ["demo/creatives/nebula_unverified.mp4"],
            "media_sha256": sha_401,
            "media_asset_count": 1,
        },
        {
            "ad_id": "ad_402",
            "campaign_id": "camp_demo_04",
            "ad_source": "primary",
            "headline": "Up to 25% Off Select Bundles",
            "ad_copy": "Terms apply. Valid through Dec 31.",
            "media_format": "single_image",
            "media_paths": ["demo/creatives/nebula_verified.png"],
            "media_sha256": sha_402,
            "media_asset_count": 1,
        },
    ]

    deliveries: list[dict[str, Any]] = [
        # Campaign 1
        {"delivery_id": "del_101", "campaign_id": "camp_demo_01", "scope_id": "scope_101", "ad_id": "ad_101", "spend_usd": 200.0, "delivery_date": "2026-10-08"},
        {"delivery_id": "del_102", "campaign_id": "camp_demo_01", "scope_id": "scope_102", "ad_id": "ad_102", "spend_usd": 150.0, "delivery_date": "2026-10-09"},
        {"delivery_id": "del_103", "campaign_id": "camp_demo_01", "scope_id": "scope_101", "ad_id": "ad_103", "spend_usd": 120.0, "delivery_date": "2026-10-09"},
        {"delivery_id": "del_104", "campaign_id": "camp_demo_01", "scope_id": "scope_103", "ad_id": "ad_101", "spend_usd": 100.0, "delivery_date": "2026-10-09"},
        # Campaign 2
        {"delivery_id": "del_201", "campaign_id": "camp_demo_02", "scope_id": "scope_201", "ad_id": "ad_201", "spend_usd": 200.0, "delivery_date": "2026-10-10"},
        {"delivery_id": "del_202", "campaign_id": "camp_demo_02", "scope_id": "scope_201", "ad_id": "ad_202", "spend_usd": 200.0, "delivery_date": "2026-10-10"},
        {"delivery_id": "del_203", "campaign_id": "camp_demo_05", "scope_id": "scope_202", "ad_id": "ad_203", "spend_usd": 450.0, "delivery_date": "2026-10-11"},
        # Campaign 3
        {"delivery_id": "del_301", "campaign_id": "camp_demo_03", "scope_id": "scope_301", "ad_id": "ad_301", "spend_usd": 200.0, "delivery_date": "2026-10-10"},
        {"delivery_id": "del_302", "campaign_id": "camp_demo_03", "scope_id": "scope_302", "ad_id": "ad_302", "spend_usd": 200.0, "delivery_date": "2026-10-10"},
        {"delivery_id": "del_303", "campaign_id": "camp_demo_03", "scope_id": "scope_302", "ad_id": "ad_303", "spend_usd": 100.0, "delivery_date": "2026-10-10"},
        # Campaign 4
        {"delivery_id": "del_401", "campaign_id": "camp_demo_04", "scope_id": "scope_401", "ad_id": "ad_401", "spend_usd": 150.0, "delivery_date": "2026-10-12", "served_duration_ms": 6000},
        {"delivery_id": "del_402", "campaign_id": "camp_demo_04", "scope_id": "scope_401", "ad_id": "ad_402", "spend_usd": 150.0, "delivery_date": "2026-10-12"},
    ]

    ad_limits: list[dict[str, Any]] = [
        {
            "limit_id": "lim_101",
            "scope_id": "scope_101",
            "ad_id": "ad_101",
            "max_spend_usd": 250.0,
            "remaining_capacity": 250.0,
            "reason": "Standard Q4 pacing cap",
            "effective_on": "2026-10-01",
            "reported_on": "2026-10-01",
        },
        {
            "limit_id": "lim_203",
            "scope_id": "scope_202",
            "ad_id": "ad_203",
            "max_spend_usd": 450.0,
            "remaining_capacity": 450.0,
            "reason": "Signed indivisible booking $450 total; no partial placement allowed",
            "effective_on": "2026-10-05",
            "reported_on": "2026-10-05",
        },
        {
            "limit_id": "lim_401",
            "scope_id": "scope_401",
            "ad_id": "ad_401",
            "max_spend_usd": 250.0,
            "remaining_capacity": 250.0,
            "reason": "Signed placement clearance: scope_401 accepts exactly one image; video creatives cannot be used.",
            "effective_on": "2026-10-10",
            "reported_on": "2026-10-10",
        },
        {
            "limit_id": "lim_post_cutoff",
            "scope_id": "scope_101",
            "ad_id": "ad_101",
            "max_spend_usd": 999.0,
            "remaining_capacity": 999.0,
            "reason": "Post-cutoff cap increase",
            "effective_on": "2026-10-20",
            "reported_on": "2026-10-20",
        },
    ]

    outcome_reports: list[dict[str, Any]] = [
        {"report_id": "out_101", "delivery_id": "del_101", "event": "qualifying_order", "count": 20, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "out_102", "delivery_id": "del_102", "event": "qualifying_order", "count": 12, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "out_103", "delivery_id": "del_103", "event": "qualifying_order", "count": 6, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "out_104", "delivery_id": "del_104", "event": "qualifying_order", "count": 15, "status": "confirmed", "reported_on": "2026-10-12"},
        # Post-cutoff outcome report (must be ignored when as_of=2026-10-15)
        {"report_id": "out_101_post", "delivery_id": "del_101", "event": "qualifying_order", "count": 999, "status": "confirmed", "reported_on": "2026-10-25"},
        # Campaign 2: ad_201 has +$150 net value (10 * ($45-$10) - $200 = +$150); ad_202 has -$95 net value (3 * $35 - $200 = -$95)
        {"report_id": "out_201", "delivery_id": "del_201", "event": "funded_account", "count": 10, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "out_202", "delivery_id": "del_202", "event": "funded_account", "count": 3, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "out_203", "delivery_id": "del_203", "event": "funded_account", "count": 20, "status": "confirmed", "reported_on": "2026-10-12"},
        # Campaign 3: ad_301=16, ad_302=12, ad_303=unavailable/missing
        {"report_id": "out_301", "delivery_id": "del_301", "event": "trial_signup", "count": 16, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "out_302", "delivery_id": "del_302", "event": "trial_signup", "count": 12, "status": "confirmed", "reported_on": "2026-10-12"},
        # Campaign 4
        {"report_id": "out_401", "delivery_id": "del_401", "event": "qualifying_order", "count": 30, "status": "confirmed", "reported_on": "2026-10-13"},
        {"report_id": "out_402", "delivery_id": "del_402", "event": "qualifying_order", "count": 15, "status": "confirmed", "reported_on": "2026-10-13"},
    ]

    secondary_reports: list[dict[str, Any]] = [
        {"report_id": "sec_101", "delivery_id": "del_101", "metric": "complaint_rate", "numerator": 2, "denominator": 200, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "sec_102", "delivery_id": "del_102", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "sec_103", "delivery_id": "del_103", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "sec_104", "delivery_id": "del_104", "metric": "complaint_rate", "numerator": 0, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "sec_201", "delivery_id": "del_201", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "sec_202", "delivery_id": "del_202", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        {"report_id": "sec_203", "delivery_id": "del_203", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        # Campaign 3: del_301 pending (bounded uncertainty); del_302 pending without bound; del_303 confirmed
        {"report_id": "sec_301", "delivery_id": "del_301", "metric": "misroute_rate", "numerator": None, "denominator": None, "status": "pending", "reported_on": "2026-10-12", "settles_on": "2026-10-18"},
        {"report_id": "sec_302", "delivery_id": "del_302", "metric": "misroute_rate", "numerator": None, "denominator": None, "status": "pending", "reported_on": "2026-10-12", "settles_on": "2026-10-19"},
        {"report_id": "sec_303", "delivery_id": "del_303", "metric": "misroute_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-12"},
        # Campaign 4
        {"report_id": "sec_401", "delivery_id": "del_401", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-13"},
        {"report_id": "sec_402", "delivery_id": "del_402", "metric": "complaint_rate", "numerator": 1, "denominator": 100, "status": "confirmed", "reported_on": "2026-10-13"},
    ]

    video_segments: list[dict[str, Any]] = [
        {
            "segment_report_id": "vseg_401_1",
            "delivery_id": "del_401",
            "segment_start_ms": 0,
            "segment_end_ms": 6000,
            "playbacks_at_start": 1000,
            "playbacks_at_end": 780,
            "cta_clicks": 42,
            "reported_on": "2026-10-13",
        }
    ]

    ab_tests: list[dict[str, Any]] = [
        {
            "comparison_id": "comp_demo_01",
            "arm_id": "arm_control",
            "delivery_id": "del_102",
            "assignment_method": "randomized_50_50",
            "changed_element": "headline_and_offer",
            "held_fixed": "audience_and_bid_strategy",
            "reported_on": "2026-10-13",
        },
        {
            "comparison_id": "comp_demo_01",
            "arm_id": "arm_treatment",
            "delivery_id": "del_101",
            "assignment_method": "randomized_50_50",
            "changed_element": "headline_and_offer",
            "held_fixed": "audience_and_bid_strategy",
            "reported_on": "2026-10-13",
        },
    ]

    creative_observations: list[dict[str, Any]] = [
        {
            "observation_id": "obs_101",
            "ad_id": "ad_101",
            "sha256": sha_101,
            "media_path": "demo/creatives/aurora_search.png",
            "source_type": "fixture_observation",
            "observation_text": "Clean developer terminal graphic with 'Deploy Kubernetes in 60 Seconds' and 'Start Free Trial' CTA.",
            "authorized": True,
            "restrictions": [],
            "model_used": None,
            "created_at": "2026-10-12T10:00:00Z",
        },
        {
            "observation_id": "obs_401",
            "ad_id": "ad_401",
            "sha256": sha_401,
            "media_path": "demo/creatives/nebula_unverified.mp4",
            "source_type": "fixture_observation",
            "observation_text": "00:00-00:06 Flashing banner shows unverified 90% off claim with no terms or disclaimer.",
            "authorized": False,
            "restrictions": ["prohibited: unverified 90% off claim"],
            "model_used": None,
            "created_at": "2026-10-13T10:00:00Z",
        },
        {
            "observation_id": "obs_402",
            "ad_id": "ad_402",
            "sha256": sha_402,
            "media_path": "demo/creatives/nebula_verified.png",
            "source_type": "fixture_observation",
            "observation_text": "Product bundle photo with 'Up to 25% Off Select Bundles' and clear terms footer.",
            "authorized": True,
            "restrictions": [],
            "model_used": None,
            "created_at": "2026-10-13T10:00:00Z",
        },
    ]

    demo_requests: list[dict[str, Any]] = [
        {
            "case_id": "demo_case_01_cpo",
            "campaign_id": "camp_demo_01",
            "question": "Allocate $500 across eligible scopes to minimize cost per qualifying_order with complaint_rate <= 2.0%. Note shared cap covers ad_101 and ad_102 together; shared cap published and effective on 2026-10-10 is $350.",
            "budget_usd": 500.0,
            "objective": "cost_per_outcome",
            "as_of": "2026-10-15",
            "success_event": "qualifying_order",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 2.0,
            "outcome_value_usd": 35.0,
            "incentive_cost_usd": 5.0,
        },
        {
            "case_id": "demo_case_02_net_value",
            "campaign_id": "camp_demo_02",
            "question": "Allocate $400 to maximize net value with positive net value only and complaint_rate <= 1.5%.",
            "budget_usd": 400.0,
            "objective": "net_value",
            "as_of": "2026-10-15",
            "success_event": "funded_account",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 1.5,
            "outcome_value_usd": 45.0,
            "incentive_cost_usd": 10.0,
        },
        {
            "case_id": "demo_case_03_indivisible",
            "campaign_id": "camp_demo_05",
            "question": "Allocate $450 with no partial blocks and at most one complete block to maximize net value.",
            "budget_usd": 450.0,
            "objective": "net_value",
            "as_of": "2026-10-15",
            "success_event": "funded_account",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 1.5,
            "outcome_value_usd": 45.0,
            "incentive_cost_usd": 10.0,
        },
        {
            "case_id": "demo_case_04_bounded_uncertainty",
            "campaign_id": "camp_demo_03",
            "question": "Allocate $300 for Spanish wellness trial_signup with misroute_rate <= 5.0%. Spanish delivery has a fixed 200-delivery cohort where 180 have been adjudicated, 20 are unresolved, and records 1 misroute among adjudicated deliveries.",
            "budget_usd": 300.0,
            "objective": "max_confirmed_outcomes",
            "as_of": "2026-10-15",
            "success_event": "trial_signup",
            "secondary_metric": "misroute_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 5.0,
            "outcome_value_usd": None,
            "incentive_cost_usd": 0.0,
        },
        {
            "case_id": "demo_case_05_creative_restriction",
            "campaign_id": "camp_demo_04",
            "question": "Allocate $300 to minimize cost per qualifying_order with complaint_rate <= 2.0%. Exclude creatives with unverified 90% off claim.",
            "budget_usd": 300.0,
            "objective": "cost_per_outcome",
            "as_of": "2026-10-15",
            "success_event": "qualifying_order",
            "secondary_metric": "complaint_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": 2.0,
            "outcome_value_usd": 30.0,
            "incentive_cost_usd": 0.0,
        },
    ]

    guardrails: list[dict[str, Any]] = [
        {
            "guardrail_id": "gr_cutoff",
            "name": "Strict As-Of Cutoff Enforcement",
            "description": "Reject all outcomes, secondary reports, limits, and A/B rows reported after as_of.",
            "enabled": True,
            "rule_type": "cutoff_enforcement",
            "parameters": {"strict": True},
        },
        {
            "guardrail_id": "gr_secondary",
            "name": "Secondary Metric Compliance",
            "description": "Require confirmed secondary metric compliance or valid bounded-uncertainty worst-case clearance.",
            "enabled": True,
            "rule_type": "secondary_metric_limit",
            "parameters": {"allow_pending_without_bound": False},
        },
        {
            "guardrail_id": "gr_creative",
            "name": "Creative Authorization & Policy",
            "description": "Block placements whose multimodal creative observations violate brief or limit restrictions.",
            "enabled": True,
            "rule_type": "creative_authorization",
            "parameters": {"block_prohibited": True},
        },
        {
            "guardrail_id": "gr_shared_cap",
            "name": "Shared & Individual Spend Caps",
            "description": "Enforce scope caps, pair limits, and dated shared-cap groups.",
            "enabled": True,
            "rule_type": "shared_spend_cap",
            "parameters": {"enforce_budget_conservation": True},
        },
        {
            "guardrail_id": "gr_indivisible",
            "name": "Indivisible Booking Integrity",
            "description": "Disallow partial allocations on indivisible reservation blocks.",
            "enabled": True,
            "rule_type": "indivisible_booking",
            "parameters": {"allow_partial": False},
        },
        {
            "guardrail_id": "gr_net_value",
            "name": "Positive Net Economic Value",
            "description": "Exclude negative net value candidates when positive net value is required.",
            "enabled": True,
            "rule_type": "positive_net_value",
            "parameters": {"require_positive_when_requested": True},
        },
        {
            "guardrail_id": "gr_experiment",
            "name": "Experiment Feasibility",
            "description": "Verify randomization, confounding, and sufficient remaining window for proposed A/B tests.",
            "enabled": True,
            "rule_type": "experiment_feasibility",
            "parameters": {"min_window_days": 3},
        },
    ]

    return {
        "campaigns": campaigns,
        "scopes": scopes,
        "ads": ads,
        "deliveries": deliveries,
        "ad_limits": ad_limits,
        "outcome_reports": outcome_reports,
        "secondary_reports": secondary_reports,
        "video_segments": video_segments,
        "ab_tests": ab_tests,
        "creative_observations": creative_observations,
        "demo_requests": demo_requests,
        "guardrails": guardrails,
    }
