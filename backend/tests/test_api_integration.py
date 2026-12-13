"""FastAPI integration tests covering /api/v1, health, docs, CSV import, and error handling."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_ready_docs_and_openapi(client: TestClient) -> None:
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_ready = client.get("/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["ready"] is True
    assert r_ready.json()["storage_ok"] is True

    r_docs = client.get("/docs")
    assert r_docs.status_code == 200

    r_openapi = client.get("/openapi.json")
    assert r_openapi.status_code == 200
    assert "/api/v1/optimizer/run" in r_openapi.json()["paths"]


def test_system_capabilities_deterministic_without_api_key(client: TestClient) -> None:
    res = client.get("/api/v1/system/capabilities")
    assert res.status_code == 200
    body = res.json()
    assert body["deterministic_available"] is True
    assert body["live_ai_available"] is False
    assert body["ai_provider"] == "deterministic"


def test_dashboard_and_campaigns_endpoints(client: TestClient) -> None:
    dash = client.get("/api/v1/dashboard/summary")
    assert dash.status_code == 200
    assert dash.json()["total_campaigns"] == 5

    camps = client.get("/api/v1/campaigns")
    assert camps.status_code == 200
    assert camps.json()["total"] == 5

    detail = client.get("/api/v1/campaigns/camp_demo_01")
    assert detail.status_code == 200
    assert len(detail.json()["scopes"]) == 3

    missing = client.get("/api/v1/campaigns/nonexistent")
    assert missing.status_code == 404
    assert missing.json()["error"] == "http_error"


def test_optimizer_run_cache_and_live_ai_guard(client: TestClient) -> None:
    payload = {
        "case_id": "demo_case_01_cpo",
        "campaign_id": "camp_demo_01",
        "question": "Allocate $500 across eligible scopes to minimize cost per qualifying_order with complaint_rate <= 2.0%. Shared cap covers ad_101 and ad_102 together; shared cap published and effective on 2026-10-10 is $350.",
        "budget_usd": 500.0,
        "objective": "cost_per_outcome",
        "as_of": "2026-10-15",
        "success_event": "qualifying_order",
        "secondary_metric": "complaint_rate",
        "secondary_operator": "<=",
        "secondary_limit_pct": 2.0,
        "outcome_value_usd": 35.0,
        "incentive_cost_usd": 5.0,
        "use_live_ai": False,
    }
    r1 = client.post("/api/v1/optimizer/run", json=payload)
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["cache_hit"] is False
    assert b1["execution_mode"] == "deterministic"
    dec_id = b1["decision"]["decision_id"]

    # Second identical request hits content-hash cache
    r2 = client.post("/api/v1/optimizer/run", json=payload)
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is True
    assert r2.json()["decision"]["decision_id"] == dec_id

    # Decision retrieval
    r_get = client.get(f"/api/v1/optimizer/decisions/{dec_id}")
    assert r_get.status_code == 200
    assert r_get.json()["decision_id"] == dec_id

    # Requesting live AI without server-side key returns 400 (never fabricates)
    live_payload = {**payload, "use_live_ai": True}
    r_live = client.post("/api/v1/optimizer/run", json=live_payload)
    assert r_live.status_code == 400


def test_optimizer_invalid_inputs(client: TestClient) -> None:
    bad = {
        "campaign_id": "camp_demo_01",
        "question": "hi",
        "budget_usd": -10,
        "objective": "invalid_obj",
        "as_of": "not-a-date",
    }
    res = client.post("/api/v1/optimizer/run", json=bad)
    assert res.status_code == 422
    assert res.json()["error"] == "validation_error"


def test_creatives_experiments_guardrails_and_audit(client: TestClient) -> None:
    cre = client.get("/api/v1/creatives")
    assert cre.status_code == 200
    assert len(cre.json()["observations"]) >= 3

    exp = client.get("/api/v1/experiments")
    assert exp.status_code == 200
    assert len(exp.json()["comparisons"]) >= 1

    feas = client.post(
        "/api/v1/experiments/feasibility",
        json={
            "campaign_id": "camp_demo_03",
            "question": "Propose a clean A/B test comparing ad_301 vs ad_302 for 7 days starting 2026-10-16.",
            "as_of": "2026-10-15",
        },
    )
    assert feas.status_code == 200
    assert "has_signed_test_terms" in feas.json()

    gr = client.get("/api/v1/guardrails")
    assert gr.status_code == 200
    assert len(gr.json()["guardrails"]) >= 5

    upd = client.patch("/api/v1/guardrails/gr_secondary", json={"enabled": True})
    assert upd.status_code == 200

    audit = client.get("/api/v1/audit")
    assert audit.status_code == 200
    assert audit.json()["usage_summary"]["recorded_attempts"] == 0


def test_csv_template_import_and_safety_limits(client: TestClient) -> None:
    tpl = client.get("/api/v1/imports/template")
    assert tpl.status_code == 200
    assert "case_id,campaign_id" in tpl.text

    # Valid CSV import
    res = client.post(
        "/api/v1/imports/csv",
        files={"file": ("batch.csv", tpl.text.encode("utf-8"), "text/csv")},
    )
    assert res.status_code == 200
    assert res.json()["valid"] is True
    assert res.json()["imported_cases"] == 1

    # Non-CSV extension rejected
    bad_ext = client.post(
        "/api/v1/imports/csv",
        files={"file": ("evil.exe", b"abc", "application/octet-stream")},
    )
    assert bad_ext.status_code == 200
    assert bad_ext.json()["valid"] is False

    # Oversized upload rejected (> 1024 bytes in test_settings)
    oversize = client.post(
        "/api/v1/imports/csv",
        files={"file": ("big.csv", b"a" * 2048, "text/csv")},
    )
    assert oversize.status_code == 200
    assert oversize.json()["valid"] is False
    assert "maximum allowed size" in oversize.json()["errors"][0]
