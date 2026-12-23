"""B02 Production Foundation Hardening: config validation, 503 readiness, Alembic, and PostgreSQL tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from backend.adapters.postgres import PostgresStorageAdapter
from backend.api.app import create_app
from backend.api.dependencies import get_storage_adapter
from backend.config import Settings
from backend.models.domain import CreativeObservation
from backend.models.schemas import OptimizeRequestSchema
from backend.providers.registry import ProviderRegistry
from backend.services.orchestrator import OptimizationOrchestrator


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_fail_fast_production_config_validation() -> None:
    # 1. Production requires postgres (never falls back to local)
    with pytest.raises(ValidationError):
        Settings(environment="production", execution_mode="live", storage_backend="local")

    # 2. Production forbids demo mode
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            execution_mode="demo",
            storage_backend="postgres",
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
        )

    # 3. Production forbids wildcard CORS with credentials
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            execution_mode="live",
            storage_backend="postgres",
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
            cors_origins=["*"],
            cors_allow_credentials=True,
        )

    # 4. Postgres backend requires database_url
    with pytest.raises(ValidationError):
        Settings(environment="development", storage_backend="postgres", database_url=None)


def test_readiness_returns_503_when_db_or_migrations_unhealthy() -> None:
    # Point to an unreachable PostgreSQL port -> /ready must return 503
    bad_settings = Settings(
        environment="test",
        execution_mode="live",
        storage_backend="postgres",
        database_url="postgresql+psycopg://adastra:bad@127.0.0.1:59999/nope",
        local_db_path=":memory:",
    )
    app = create_app(bad_settings)
    with TestClient(app) as tc:
        r = tc.get("/ready")
        assert r.status_code == 503
        body = r.json()
        assert body["ready"] is False
        assert body["storage_ok"] is False
        assert body["migrations_ok"] is False


def test_readiness_returns_503_when_migrations_missing_even_if_adapter_ok() -> None:
    class _UnmigratedAdapter:
        def health_check(self) -> bool:
            return True

        def migrations_ready(self) -> tuple[bool, str]:
            return False, "alembic_version table empty"

    cfg = Settings(
        environment="test",
        execution_mode="live",
        storage_backend="postgres",
        database_url="postgresql+psycopg://adastra:x@127.0.0.1:5432/adastra",
    )
    app = create_app(cfg)
    app.dependency_overrides[get_storage_adapter] = lambda: _UnmigratedAdapter()
    with TestClient(app) as tc:
        r = tc.get("/ready")
        assert r.status_code == 503
        assert r.json()["ready"] is False
        assert r.json()["migrations_ok"] is False


@pytest.mark.skipif(
    not os.environ.get("ADASTRA_TEST_DATABASE_URL"),
    reason="Set ADASTRA_TEST_DATABASE_URL to run real PostgreSQL integration tests.",
)
def test_postgres_migrations_crud_restart_persistence_and_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    db_url = os.environ["ADASTRA_TEST_DATABASE_URL"]
    monkeypatch.setenv("ADASTRA_DATABASE_URL", db_url)

    alembic_cfg = AlembicConfig(str(REPO_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # Clean slate: downgrade base -> upgrade 0001 -> upgrade head (0002)
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "0001_initial_schema")
    command.upgrade(alembic_cfg, "head")

    # 1. Initialize PostgresStorageAdapter with demo seed and verify readiness=200
    pg1 = PostgresStorageAdapter(database_url=db_url, seed_demo=True)
    assert pg1.health_check() is True
    mig_ok, rev = pg1.migrations_ready()
    assert mig_ok is True
    assert rev == "0003_ai_gateway_governance"

    cfg = Settings(
        environment="staging",
        execution_mode="demo",
        storage_backend="postgres",
        database_url=db_url,
    )
    app = create_app(cfg)
    app.dependency_overrides[get_storage_adapter] = lambda: pg1
    with TestClient(app) as tc:
        r_ready = tc.get("/ready")
        assert r_ready.status_code == 200
        assert r_ready.json()["ready"] is True
        assert r_ready.json()["migrations_ok"] is True

    # 2. Run optimization, update guardrail, save observation, and import request
    reg = ProviderRegistry(cfg)
    orch = OptimizationOrchestrator(adapter=pg1, registry=reg)
    req = pg1.get_demo_request("demo_case_01_cpo")
    assert req is not None
    dec, _ = orch.run_optimization(OptimizeRequestSchema(**req))
    assert dec.validation_passed is True

    pg1.update_guardrail("gr_experiment", parameters={"min_window_days": 9})
    pg1.save_creative_observation(
        CreativeObservation(
            observation_id="obs_pg_01",
            ad_id="ad_101",
            sha256="abc123",
            media_path="demo/creatives/test.png",
            source_type="fixture_observation",
            observation_text="PG persisted observation",
            authorized=True,
            restrictions=[],
            created_at="2026-12-24T00:00:00Z",
        )
    )
    pg1.save_imported_requests([{**req, "case_id": "pg_imported_01"}])

    # 3. Transactional rollback test: invalid delivery FK must roll back without partial writes
    with pytest.raises(Exception):
        pg1.save_imported_evidence([
            {
                "record_type": "delivery",
                "record_id": "del_bad_fk",
                "payload": {
                    "delivery_id": "del_bad_fk",
                    "campaign_id": "nonexistent_campaign",
                    "scope_id": "scope_101",
                    "ad_id": "ad_101",
                    "spend_usd": 50.0,
                    "delivery_date": "2026-10-14",
                },
            }
        ])

    # 4. Restart simulation: create a brand-new PostgresStorageAdapter (seed_demo=False) and verify persistence
    pg2 = PostgresStorageAdapter(database_url=db_url, seed_demo=False)
    assert pg2.get_decision(dec.decision_id) is not None
    gr_map = {g.guardrail_id: g for g in pg2.list_guardrails()}
    assert gr_map["gr_experiment"].parameters.get("min_window_days") == 9
    assert any(o.observation_id == "obs_pg_01" for o in pg2.list_creative_observations())
    assert pg2.get_demo_request("pg_imported_01") is not None
    assert all(d["delivery_id"] != "del_bad_fk" for d in pg2.list_deliveries())
