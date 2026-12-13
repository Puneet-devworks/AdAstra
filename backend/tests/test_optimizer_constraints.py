"""Regression and engine constraint tests adapted to synthetic fixtures (0 API calls)."""

from __future__ import annotations

from backend.adapters.local import LocalStorageAdapter
from backend.engine.constraints import asks_for_proposed_test, validate_plan
from backend.engine.feasibility import evaluate_bounded_uncertainty, evaluate_experiment_feasibility
from backend.engine.governor import UsageGovernor, classify_exception
from backend.engine.optimizer import extract_economic_terms_from_text, optimize_allocation
from backend.providers.deterministic import DeterministicProvider


def _run_demo_case(adapter: LocalStorageAdapter, case_id: str) -> dict:
    req = adapter.get_demo_request(case_id)
    assert req is not None, f"Missing demo case {case_id}"
    ctx = adapter.build_case_context(req)
    provider = DeterministicProvider()
    res = provider.generate_plan(req, ctx)
    return {"req": req, "ctx": ctx, "res": res}


def test_cpo_and_shared_cap_and_cutoff_enforcement(local_adapter: LocalStorageAdapter) -> None:
    out = _run_demo_case(local_adapter, "demo_case_01_cpo")
    ctx = out["ctx"]
    plan = out["res"]["plan"]
    val = out["res"]["validation"]

    assert val["valid"] is True, f"Validation errors: {val['errors']}"
    # Post-cutoff outcome out_101_post (999) and lim_post_cutoff (999) must be excluded
    assert "out_101_post" in ctx["post_cutoff_ids"]
    assert "lim_post_cutoff" in ctx["post_cutoff_ids"]

    # Budget conservation
    alloc_sum = sum(a["allocation_usd"] for a in plan["allocations"])
    assert abs(alloc_sum + plan["unallocated_budget_usd"] - 500.0) < 1e-6

    # Shared cap covers ad_101 and ad_102 together <= $350
    shared_spend = sum(
        a["allocation_usd"]
        for a in plan["allocations"]
        if a["ad_variant_id"] in {"ad_101", "ad_102"}
    )
    assert shared_spend <= 350.0 + 1e-6
    # Ineligible scope_103 must never be funded
    assert all(a["scope"]["scope_id"] != "scope_103" for a in plan["allocations"])


def test_net_value_excludes_negative_net_value(local_adapter: LocalStorageAdapter) -> None:
    out = _run_demo_case(local_adapter, "demo_case_02_net_value")
    plan = out["res"]["plan"]
    assert out["res"]["validation"]["valid"] is True
    funded_ads = {a["ad_variant_id"] for a in plan["allocations"]}
    assert "ad_201" in funded_ads
    # ad_202 has negative net value (-$95) and must be excluded
    assert "ad_202" not in funded_ads


def test_indivisible_booking_no_partial_blocks(local_adapter: LocalStorageAdapter) -> None:
    out = _run_demo_case(local_adapter, "demo_case_03_indivisible")
    plan = out["res"]["plan"]
    assert out["res"]["validation"]["valid"] is True
    # Only at most one complete block; ad_203 reservation is $450
    assert len(plan["allocations"]) == 1
    assert plan["allocations"][0]["ad_variant_id"] == "ad_203"
    assert plan["allocations"][0]["allocation_usd"] == 450


def test_bounded_uncertainty_and_missing_pending_outcomes(local_adapter: LocalStorageAdapter) -> None:
    out = _run_demo_case(local_adapter, "demo_case_04_bounded_uncertainty")
    ctx = out["ctx"]
    plan = out["res"]["plan"]
    assert out["res"]["validation"]["valid"] is True

    bu = evaluate_bounded_uncertainty(ctx)
    assert bu["has_bounded_uncertainty"] is True
    # Worst case (1 + 20) / 200 = 10.5% > 5.0%, so Spanish cohort is NOT authorized
    assert bu["authorized"] is False
    # ad_302 has pending secondary without bound, ad_303 has missing outcomes -> 0 allocations
    assert plan["allocations"] == []
    assert plan["unallocated_budget_usd"] == 300.0


def test_creative_restriction_blocks_prohibited_ad(local_adapter: LocalStorageAdapter) -> None:
    out = _run_demo_case(local_adapter, "demo_case_05_creative_restriction")
    plan = out["res"]["plan"]
    assert out["res"]["validation"]["valid"] is True
    assert out["res"]["source_type"] == "fixture_observation"
    funded_ads = {a["ad_variant_id"] for a in plan["allocations"]}
    # ad_401 has unverified 90% off claim -> prohibited
    assert "ad_401" not in funded_ads
    assert "ad_402" in funded_ads


def test_max_confirmed_outcomes_objective(local_adapter: LocalStorageAdapter) -> None:
    req = {
        "case_id": "custom_max_outcomes",
        "campaign_id": "camp_demo_01",
        "question": "Allocate $200 to maximize confirmed qualifying_order outcomes with complaint_rate <= 2.0%.",
        "budget_usd": 200.0,
        "objective": "max_confirmed_outcomes",
        "as_of": "2026-10-15",
        "success_event": "qualifying_order",
        "secondary_metric": "complaint_rate",
        "secondary_operator": "<=",
        "secondary_limit_pct": 2.0,
    }
    ctx = local_adapter.build_case_context(req)
    terms = extract_economic_terms_from_text(ctx)
    opt = optimize_allocation(ctx, terms)
    assert opt["allocations"]
    assert opt["allocations"][0]["ad_variant_id"] == "ad_101"


def test_experiment_feasibility_check(local_adapter: LocalStorageAdapter) -> None:
    req = {
        "case_id": "exp_test_01",
        "campaign_id": "camp_demo_03",
        "question": "Propose a clean A/B test comparing ad_301 vs ad_302 for 7 days starting 2026-10-16.",
        "budget_usd": 100.0,
        "objective": "max_confirmed_outcomes",
        "as_of": "2026-10-15",
        "success_event": "trial_signup",
        "secondary_metric": "misroute_rate",
        "secondary_operator": "<=",
        "secondary_limit_pct": 5.0,
    }
    assert asks_for_proposed_test(req["question"]) is True
    ctx = local_adapter.build_case_context(req)
    feas = evaluate_experiment_feasibility(ctx)
    assert "has_signed_test_terms" in feas


def test_governor_exception_classification_and_budget_cap() -> None:
    cat, retryable, _ = classify_exception(RuntimeError("401 UNAUTHENTICATED: API key not valid"))
    assert cat == "auth_401"
    assert retryable is False

    gov = UsageGovernor(max_api_calls=1, max_total_tokens=1000, max_cost_usd=0.05)
    res = gov.reserve(est_tokens=500, est_cost_usd=0.01)
    assert res.reservation_id
    gov.reconcile(res, {"total_tokens": 400}, actual_cost_usd=0.01)
    assert gov.calls_completed == 1


def test_validate_plan_rejects_budget_mismatch(local_adapter: LocalStorageAdapter) -> None:
    req = local_adapter.get_demo_request("demo_case_01_cpo")
    assert req is not None
    ctx = local_adapter.build_case_context(req)
    errors, _ = validate_plan(
        [{"ad_variant_id": "ad_101", "scope": {"scope_id": "scope_101"}, "allocation_usd": 999}],
        0.0,
        [],
        [],
        [],
        "Invalid budget test",
        ctx,
    )
    assert len(errors) > 0
