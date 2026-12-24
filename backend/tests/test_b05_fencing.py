"""B05 tests: renewable distributed leases, fencing tokens, and crash recovery."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.adapters.local import LocalStorageAdapter
from backend.models.domain import DEMO_WORKSPACE_ID


def test_local_renewable_lease_and_fencing(tmp_path: Path) -> None:
    adapter = LocalStorageAdapter(db_path=tmp_path / "fence.db", seed_demo=True)

    # Worker 1 acquires lease with fence_token = 1
    l1 = adapter.acquire_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_fence_1",
        owner_id="worker_1",
        ttl_seconds=60,
    )
    assert l1["acquired"] is True
    assert l1["fence_token"] == 1

    # Worker 1 can renew while owner_id & fence_token match
    assert adapter.renew_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_fence_1",
        owner_id="worker_1",
        fence_token=1,
        ttl_seconds=60,
    ) is True

    # Simulate lease expiry so Worker 2 takes over with fence_token = 2
    with adapter._lock:
        adapter._conn.execute(
            "UPDATE inflight_requests SET expires_at = '2020-01-01T00:00:00+00:00' WHERE request_fingerprint = 'fp_fence_1'"
        )
        adapter._conn.commit()

    l2 = adapter.acquire_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_fence_1",
        owner_id="worker_2",
        ttl_seconds=60,
    )
    assert l2["acquired"] is True
    assert l2["fence_token"] == 2

    # Stale Worker 1 can neither renew nor complete (fenced out!)
    assert adapter.renew_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_fence_1",
        owner_id="worker_1",
        fence_token=1,
        ttl_seconds=60,
    ) is False
    assert adapter.complete_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_fence_1",
        owner_id="worker_1",
        fence_token=1,
        status="completed",
        decision_id="dec_stale",
    ) is False

    # Worker 2 completes cleanly with fence_token = 2
    assert adapter.complete_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID,
        fingerprint="fp_fence_1",
        owner_id="worker_2",
        fence_token=2,
        status="completed",
        decision_id="dec_fresh",
    ) is True


def test_crash_recovery_unknown_liability_preserved(tmp_path: Path) -> None:
    adapter = LocalStorageAdapter(db_path=tmp_path / "crash.db", seed_demo=True)
    res = adapter.reserve_ai_budget(
        workspace_id=DEMO_WORKSPACE_ID,
        request_id="crash_1",
        provider="gemini",
        model="gemini-2.5-flash",
        est_tokens=5000,
        est_cost_usd=0.05,
    )
    with adapter._lock:
        adapter._conn.execute(
            "UPDATE ai_reservations SET created_at = '2020-01-01T00:00:00+00:00' WHERE reservation_id = ?",
            (res["reservation_id"],),
        )
        adapter._conn.commit()

    assert adapter.reconcile_stale_reservations(max_age_seconds=30) == 1
    summary = adapter.get_ai_usage_summary(DEMO_WORKSPACE_ID)
    assert summary["reserved_calls"] == 0
    assert summary["unknown_cost_liability_usd"] == pytest.approx(0.05, rel=1e-6)
    assert summary["remaining_cost_usd"] == pytest.approx(0.45, rel=1e-6)


@pytest.mark.skipif(
    not os.environ.get("ADASTRA_TEST_DATABASE_URL"),
    reason="ADASTRA_TEST_DATABASE_URL not configured",
)
def test_postgres_fencing_and_lease_renewal() -> None:
    from backend.adapters.postgres import PostgresStorageAdapter

    pg = PostgresStorageAdapter(database_url=os.environ["ADASTRA_TEST_DATABASE_URL"], seed_demo=True)
    fp = "fp_pg_fence_test"
    l1 = pg.acquire_inflight_lock(workspace_id=DEMO_WORKSPACE_ID, fingerprint=fp, owner_id="pod_a", ttl_seconds=60)
    assert l1["acquired"] is True
    f1 = int(l1["fence_token"])
    assert pg.renew_inflight_lock(workspace_id=DEMO_WORKSPACE_ID, fingerprint=fp, owner_id="pod_a", fence_token=f1) is True
    assert pg.renew_inflight_lock(workspace_id=DEMO_WORKSPACE_ID, fingerprint=fp, owner_id="pod_b", fence_token=f1) is False
    assert pg.complete_inflight_lock(
        workspace_id=DEMO_WORKSPACE_ID, fingerprint=fp, owner_id="pod_a", fence_token=f1, status="completed", decision_id="dec_pg_f1"
    ) is True
