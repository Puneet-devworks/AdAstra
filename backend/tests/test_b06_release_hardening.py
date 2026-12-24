"""B06 release-hardening tests: ungoverned provider rejection, atomic fenced saves, request correlation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.adapters.local import LocalStorageAdapter
from backend.api.app import create_app
from backend.config import Settings
from backend.engine.governor import FatalApiError
from backend.models.domain import DEMO_WORKSPACE_ID, OptimizationDecision
from backend.providers.base import AIProvider
from backend.providers.gateway import AIGateway, redact_secrets


class _UngovernedProvider(AIProvider):
    _model_name = "gemini-2.5-flash"

    @property
    def provider_name(self) -> str:
        return "ungoverned_mock"

    def is_configured(self) -> bool:
        return True

    def generate_plan(self, request: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        return {"plan": {"allocations": [], "unallocated_budget_usd": 100.0, "rationale": "x"}, "validation": {"valid": True, "errors": []}}


def _sample_decision(decision_id: str, fp: str) -> OptimizationDecision:
    return OptimizationDecision(
        decision_id=decision_id,
        workspace_id=DEMO_WORKSPACE_ID,
        case_id="c1",
        campaign_id="camp_a",
        request_fingerprint=fp,
        execution_mode="deterministic",
        source_type="deterministic",
        provider_used="deterministic",
        model_used="adastra-deterministic-v1",
        used_fallback=False,
        objective="max_confirmed_outcomes",
        budget_usd=100.0,
        allocations=[],
        unallocated_budget_usd=100.0,
        decision_metrics={},
        creative_recommendations=[],
        comparisons=[],
        evidence_refs=[],
        rationale="test",
        validation_passed=True,
        validation_errors=[],
        rejected_candidates=[],
        created_at="2026-03-10T00:00:00Z",
    )


def test_ungoverned_provider_rejected_in_production_and_staging(tmp_path: Path) -> None:
    adapter = LocalStorageAdapter(db_path=tmp_path / "gov.db", seed_demo=True)
    for env in ("production", "staging"):
        settings = Settings.model_construct(
            environment=env,
            execution_mode="demo",
            storage_backend="local",
            ai_enabled=True,
            max_api_calls=25,
            max_total_tokens=120000,
            max_cost_usd=0.50,
            max_concurrent_ai_requests=8,
            global_rate_limit_per_minute=60,
            ai_model="gemini-2.5-flash",
            gemini_model="gemini-2.5-flash",
        )
        gw = AIGateway(adapter, settings)
        with pytest.raises(FatalApiError, match="DurableUsageGovernor"):
            gw.execute_live_plan(
                workspace_id=DEMO_WORKSPACE_ID,
                request_id=f"req_{env}",
                primary_provider=_UngovernedProvider(),
                fallback_provider=None,
                request={"question": "q"},
                ctx={},
            )


def test_atomic_save_decision_fenced_prevents_stale_commit(tmp_path: Path) -> None:
    adapter = LocalStorageAdapter(db_path=tmp_path / "fenced_save.db", seed_demo=True)
    l1 = adapter.acquire_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID, fingerprint="fp_atomic", owner_id="w1", ttl_seconds=60
    )
    assert l1["fence_token"] == 1

    # Simulate expiry and takeover by w2
    with adapter._lock:
        adapter._conn.execute(
            "UPDATE inflight_requests SET expires_at = '2020-01-01T00:00:00+00:00' WHERE request_fingerprint = 'fp_atomic'"
        )
        adapter._conn.commit()
    l2 = adapter.acquire_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID, fingerprint="fp_atomic", owner_id="w2", ttl_seconds=60
    )
    assert l2["fence_token"] == 2

    # Stale w1 cannot commit decision atomically
    assert adapter.save_decision_fenced(
        _sample_decision("dec_stale", "fp_atomic"),
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_atomic",
        owner_id="w1",
        fence_token=1,
    ) is False
    assert adapter.get_decision("dec_stale", workspace_id=DEMO_WORKSPACE_ID) is None

    # Active w2 commits atomically
    assert adapter.save_decision_fenced(
        _sample_decision("dec_fresh", "fp_atomic"),
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_atomic",
        owner_id="w2",
        fence_token=2,
    ) is True
    assert adapter.get_decision("dec_fresh", workspace_id=DEMO_WORKSPACE_ID) is not None


def test_request_correlation_header_and_secret_redaction() -> None:
    cfg = Settings(environment="development", execution_mode="demo", auth_enabled=False)
    client = TestClient(create_app(cfg))
    resp = client.get("/health", headers={"X-Request-Id": "req_trace_123"})
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-Id") == "req_trace_123"

    resp_auto = client.get("/health")
    assert resp_auto.headers.get("X-Request-Id", "").startswith("req_")

    leaked = "Error with sk-1234567890abcdefghijklmnop and Bearer abcdefghijklmnopqrstuvwx"
    cleaned = redact_secrets(leaked)
    assert "sk-" not in cleaned
    assert "abcdefghijklmnopqrstuvwx" not in cleaned
    assert "[REDACTED]" in cleaned


@pytest.mark.skipif(
    not os.environ.get("ADASTRA_TEST_DATABASE_URL"),
    reason="ADASTRA_TEST_DATABASE_URL not configured",
)
def test_postgres_atomic_save_decision_fenced() -> None:
    from backend.adapters.postgres import PostgresStorageAdapter

    pg = PostgresStorageAdapter(database_url=os.environ["ADASTRA_TEST_DATABASE_URL"], seed_demo=True)
    fp = "fp_pg_atomic_save"
    l1 = pg.acquire_inflight_lock(workspace_id=DEMO_WORKSPACE_ID, fingerprint=fp, owner_id="p1", ttl_seconds=60)
    f1 = int(l1["fence_token"])
    # Wrong owner/fence must fail
    assert pg.save_decision_fenced(
        _sample_decision("dec_pg_bad", fp),
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint=fp,
        owner_id="p_wrong",
        fence_token=f1,
    ) is False
    assert pg.save_decision_fenced(
        _sample_decision("dec_pg_ok", fp),
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint=fp,
        owner_id="p1",
        fence_token=f1,
    ) is True


def test_cors_headers_preserved_on_sanitized_500_for_allowed_origin_only() -> None:
    cfg = Settings(
        environment="development",
        execution_mode="demo",
        auth_enabled=False,
        cors_origins=["http://127.0.0.1:3000"],
        cors_allow_credentials=True,
    )
    app = create_app(cfg)

    @app.get("/_test_boom")
    def _boom() -> None:
        raise RuntimeError("secret sk-1234567890abcdefghijklmnop boom")

    client = TestClient(app, raise_server_exceptions=False)

    # Allowed origin must receive CORS headers even on sanitized 500
    r_ok = client.get("/_test_boom", headers={"Origin": "http://127.0.0.1:3000"})
    assert r_ok.status_code == 500
    assert r_ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    assert r_ok.headers.get("access-control-allow-credentials") == "true"
    assert r_ok.headers.get("x-request-id", "").startswith("req_")
    assert "sk-" not in r_ok.text

    # Disallowed origin must NOT receive Access-Control-Allow-Origin
    r_bad = client.get("/_test_boom", headers={"Origin": "https://evil.example"})
    assert r_bad.status_code == 500
    assert "access-control-allow-origin" not in r_bad.headers


@pytest.mark.skipif(
    not os.environ.get("ADASTRA_TEST_DATABASE_URL"),
    reason="ADASTRA_TEST_DATABASE_URL not configured",
)
def test_postgres_concurrent_quota_initialization() -> None:
    import uuid
    from concurrent.futures import ThreadPoolExecutor

    from backend.adapters.postgres import PostgresStorageAdapter

    db_url = os.environ["ADASTRA_TEST_DATABASE_URL"]
    pg1 = PostgresStorageAdapter(database_url=db_url, seed_demo=True)
    pg2 = PostgresStorageAdapter(database_url=db_url, seed_demo=False)
    ws_id = f"ws_quota_race_{uuid.uuid4().hex[:8]}"

    def _init(idx: int) -> dict[str, Any]:
        adapter = pg1 if idx % 2 == 0 else pg2
        if idx % 3 == 0:
            return adapter.get_ai_usage_summary(ws_id)
        return adapter.get_ai_quota(ws_id)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_init, range(12)))

    assert len(results) == 12
    for r in results:
        assert r["workspace_id"] == ws_id
