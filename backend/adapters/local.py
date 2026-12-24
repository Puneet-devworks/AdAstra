"""Lightweight local persistence adapter backed by SQLite with multi-tenant workspace isolation."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.adapters.context_builder import build_case_context_from_records
from backend.models.domain import (
    ABComparison,
    AdVariant,
    Campaign,
    CreativeObservation,
    DEMO_WORKSPACE_ID,
    DeliveryScope,
    GuardrailConfig,
    OptimizationDecision,
    User,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceRole,
)
from demo.synthetic_data import build_synthetic_dataset


MANDATORY_LOCKED_GUARDRAILS = frozenset({
    "gr_cutoff",
    "gr_creative",
    "gr_shared_cap",
    "gr_indivisible",
    "gr_net_value",
})


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


class LocalStorageAdapter(StorageAdapter):
    """Thread-safe local SQLite adapter with strict workspace_id isolation."""

    def __init__(self, db_path: str | Path = ":memory:", seed_demo: bool = True) -> None:
        self._db_path = str(db_path)
        self._seed_demo = seed_demo
        self._lock = threading.RLock()
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        if self._db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=30000")
        self._init_schema()

        raw_demo = build_synthetic_dataset() if seed_demo else {
            "campaigns": [], "scopes": [], "ads": [], "deliveries": [],
            "ad_limits": [], "outcome_reports": [], "secondary_reports": [],
            "video_segments": [], "ab_tests": [], "creative_observations": [],
            "demo_requests": [], "guardrails": build_synthetic_dataset()["guardrails"],
        }
        self._default_guardrails = raw_demo["guardrails"]
        self._datasets: dict[str, dict[str, Any]] = {}
        if seed_demo:
            self._datasets[DEMO_WORKSPACE_ID] = raw_demo

        self._seed_and_load_persisted_state()

    def _empty_workspace_dataset(self) -> dict[str, Any]:
        return {
            "campaigns": [], "scopes": [], "ads": [], "deliveries": [],
            "ad_limits": [], "outcome_reports": [], "secondary_reports": [],
            "video_segments": [], "ab_tests": [], "creative_observations": [],
            "demo_requests": [], "guardrails": self._default_guardrails,
        }

    def _ws_dataset(self, workspace_id: str) -> dict[str, Any]:
        if workspace_id not in self._datasets:
            if workspace_id == DEMO_WORKSPACE_ID and self._seed_demo:
                self._datasets[workspace_id] = build_synthetic_dataset()
            else:
                self._datasets[workspace_id] = self._empty_workspace_dataset()
        return self._datasets[workspace_id]

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    oidc_subject TEXT UNIQUE NOT NULL,
                    email TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    avatar_url TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workspaces (
                    workspace_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    slug TEXT UNIQUE NOT NULL,
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS memberships (
                    membership_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(workspace_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS invitations (
                    invitation_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    email TEXT NOT NULL,
                    role TEXT NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL,
                    invited_by TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    accepted_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    active_workspace_id TEXT,
                    expires_at TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS decisions (
                    decision_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    case_id TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    validation_passed INTEGER NOT NULL DEFAULT 1,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_usage_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    attempt_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS guardrails (
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    guardrail_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, guardrail_id)
                );
                CREATE TABLE IF NOT EXISTS creative_observations (
                    observation_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    ad_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS imported_requests (
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    case_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, case_id)
                );
                CREATE TABLE IF NOT EXISTS imported_evidence (
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    record_key TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, record_key)
                );
                CREATE TABLE IF NOT EXISTS import_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL DEFAULT 'ws_demo',
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_quotas (
                    workspace_id TEXT PRIMARY KEY,
                    max_api_calls INTEGER NOT NULL,
                    max_total_tokens INTEGER NOT NULL,
                    max_cost_usd REAL NOT NULL,
                    max_concurrent_requests INTEGER NOT NULL DEFAULT 4,
                    rate_limit_per_minute INTEGER NOT NULL DEFAULT 30,
                    allow_unpriced_models INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_reservations (
                    reservation_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    est_tokens INTEGER NOT NULL,
                    est_cost_usd REAL NOT NULL,
                    actual_tokens INTEGER,
                    actual_cost_usd REAL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    settled_at TEXT,
                    UNIQUE(workspace_id, request_id)
                );
                CREATE TABLE IF NOT EXISTS ai_provider_health (
                    provider_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    last_failure_at TEXT,
                    opened_until TEXT,
                    probe_in_flight INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS inflight_requests (
                    workspace_id TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    decision_id TEXT,
                    error_message TEXT,
                    fence_token INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, request_fingerprint)
                );
                """
            )
            # Safe migrations for pre-B03 SQLite files
            for tbl in ("decisions", "ai_usage_ledger", "creative_observations", "import_history"):
                cols = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "workspace_id" not in cols:
                    self._conn.execute(f"ALTER TABLE {tbl} ADD COLUMN workspace_id TEXT NOT NULL DEFAULT 'ws_demo'")
            dec_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(decisions)").fetchall()}
            if "validation_passed" not in dec_cols:
                self._conn.execute("ALTER TABLE decisions ADD COLUMN validation_passed INTEGER NOT NULL DEFAULT 1")
            ph_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(ai_provider_health)").fetchall()}
            if "probe_in_flight" not in ph_cols:
                self._conn.execute("ALTER TABLE ai_provider_health ADD COLUMN probe_in_flight INTEGER NOT NULL DEFAULT 0")
            inf_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(inflight_requests)").fetchall()}
            if "fence_token" not in inf_cols:
                self._conn.execute("ALTER TABLE inflight_requests ADD COLUMN fence_token INTEGER NOT NULL DEFAULT 1")
            self._conn.commit()

    def _seed_guardrails_for_ws_locked(self, workspace_id: str) -> None:
        for g in self._default_guardrails:
            g_copy = dict(g)
            g_copy["locked"] = g_copy["guardrail_id"] in MANDATORY_LOCKED_GUARDRAILS
            existing = self._conn.execute(
                "SELECT 1 FROM guardrails WHERE workspace_id = ? AND guardrail_id = ?",
                (workspace_id, g_copy["guardrail_id"]),
            ).fetchone()
            if not existing:
                self._conn.execute(
                    "INSERT INTO guardrails (workspace_id, guardrail_id, payload_json) VALUES (?, ?, ?)",
                    (workspace_id, g_copy["guardrail_id"], json.dumps(g_copy)),
                )

    def _seed_and_load_persisted_state(self) -> None:
        with self._lock:
            self._seed_guardrails_for_ws_locked(DEMO_WORKSPACE_ID)
            if self._seed_demo:
                for o in self._ws_dataset(DEMO_WORKSPACE_ID).get("creative_observations", []):
                    existing = self._conn.execute(
                        "SELECT 1 FROM creative_observations WHERE observation_id = ?",
                        (o["observation_id"],),
                    ).fetchone()
                    if not existing:
                        self._conn.execute(
                            "INSERT INTO creative_observations (observation_id, workspace_id, ad_id, payload_json) VALUES (?, ?, ?, ?)",
                            (o["observation_id"], DEMO_WORKSPACE_ID, o["ad_id"], json.dumps(o)),
                        )

            ev_rows = self._conn.execute(
                "SELECT workspace_id, record_type, payload_json FROM imported_evidence"
            ).fetchall()
            for r in ev_rows:
                self._apply_evidence_record_locked(
                    r["workspace_id"], r["record_type"], json.loads(r["payload_json"])
                )
            self._conn.commit()

    def _apply_evidence_record_locked(self, workspace_id: str, record_type: str, payload: dict[str, Any]) -> None:
        table_map = {
            "campaign": ("campaigns", "campaign_id"),
            "scope": ("scopes", "scope_id"),
            "ad": ("ads", "ad_id"),
            "delivery": ("deliveries", "delivery_id"),
            "outcome_report": ("outcome_reports", "report_id"),
            "secondary_report": ("secondary_reports", "report_id"),
        }
        if record_type not in table_map:
            return
        ds = self._ws_dataset(workspace_id)
        ds_key, id_field = table_map[record_type]
        items: list[dict[str, Any]] = ds[ds_key]
        rec_id = payload.get(id_field)
        for idx, existing in enumerate(items):
            if existing.get(id_field) == rec_id:
                items[idx] = payload
                return
        items.append(payload)

    def health_check(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    # --- Auth, Users, Workspaces, Memberships, Invitations, Sessions ---

    def upsert_user(
        self,
        *,
        oidc_subject: str,
        email: str,
        display_name: str = "",
        avatar_url: str | None = None,
    ) -> User:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE oidc_subject = ?", (oidc_subject,)
            ).fetchone()
            if row:
                self._conn.execute(
                    "UPDATE users SET email = ?, display_name = ?, avatar_url = ? WHERE user_id = ?",
                    (email, display_name or row["display_name"], avatar_url, row["user_id"]),
                )
                self._conn.commit()
                return User(
                    user_id=row["user_id"],
                    oidc_subject=oidc_subject,
                    email=email,
                    display_name=display_name or row["display_name"],
                    avatar_url=avatar_url,
                    created_at=row["created_at"],
                )
            uid = f"usr_{uuid.uuid4().hex[:12]}"
            now = _utc_now()
            self._conn.execute(
                "INSERT INTO users (user_id, oidc_subject, email, display_name, avatar_url, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (uid, oidc_subject, email, display_name, avatar_url, now),
            )
            self._conn.commit()
            return User(
                user_id=uid,
                oidc_subject=oidc_subject,
                email=email,
                display_name=display_name,
                avatar_url=avatar_url,
                created_at=now,
            )

    def get_user(self, user_id: str) -> User | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return None
        return User(**dict(row))

    def create_workspace(
        self,
        *,
        name: str,
        slug: str,
        owner_user_id: str,
        is_demo: bool = False,
    ) -> tuple[Workspace, WorkspaceMembership]:
        with self._lock:
            ws_id = DEMO_WORKSPACE_ID if is_demo else f"ws_{uuid.uuid4().hex[:12]}"
            mem_id = f"mem_{uuid.uuid4().hex[:12]}"
            now = _utc_now()
            self._conn.execute(
                "INSERT INTO workspaces (workspace_id, name, slug, is_demo, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (ws_id, name, slug, 1 if is_demo else 0, owner_user_id, now),
            )
            self._conn.execute(
                "INSERT INTO memberships (membership_id, workspace_id, user_id, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (mem_id, ws_id, owner_user_id, "Owner", now),
            )
            self._seed_guardrails_for_ws_locked(ws_id)
            self._conn.commit()
            return (
                Workspace(workspace_id=ws_id, name=name, slug=slug, is_demo=is_demo, created_by=owner_user_id, created_at=now),
                WorkspaceMembership(membership_id=mem_id, workspace_id=ws_id, user_id=owner_user_id, role="Owner", created_at=now),
            )

    def list_user_workspaces(self, user_id: str) -> list[tuple[Workspace, WorkspaceRole]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT w.*, m.role FROM workspaces w
                JOIN memberships m ON w.workspace_id = m.workspace_id
                WHERE m.user_id = ?
                ORDER BY w.created_at ASC
                """,
                (user_id,),
            ).fetchall()
        return [
            (
                Workspace(
                    workspace_id=r["workspace_id"],
                    name=r["name"],
                    slug=r["slug"],
                    is_demo=bool(r["is_demo"]),
                    created_by=r["created_by"],
                    created_at=r["created_at"],
                ),
                r["role"],
            )
            for r in rows
        ]

    def get_membership(self, workspace_id: str, user_id: str) -> WorkspaceMembership | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memberships WHERE workspace_id = ? AND user_id = ?",
                (workspace_id, user_id),
            ).fetchone()
        return WorkspaceMembership(**dict(row)) if row else None

    def list_workspace_members(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT m.membership_id, m.workspace_id, m.user_id, m.role, m.created_at,
                       u.email, u.display_name
                FROM memberships m
                JOIN users u ON m.user_id = u.user_id
                WHERE m.workspace_id = ?
                ORDER BY m.created_at ASC
                """,
                (workspace_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_member_role(
        self,
        workspace_id: str,
        user_id: str,
        role: WorkspaceRole,
    ) -> WorkspaceMembership | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memberships WHERE workspace_id = ? AND user_id = ?",
                (workspace_id, user_id),
            ).fetchone()
            if not row:
                return None
            self._conn.execute(
                "UPDATE memberships SET role = ? WHERE membership_id = ?",
                (role, row["membership_id"]),
            )
            self._conn.commit()
            return WorkspaceMembership(**{**dict(row), "role": role})

    def create_invitation(
        self,
        *,
        workspace_id: str,
        email: str,
        role: WorkspaceRole,
        invited_by: str,
        token_hash: str,
        expires_at: str,
    ) -> WorkspaceInvitation:
        with self._lock:
            inv_id = f"inv_{uuid.uuid4().hex[:12]}"
            now = _utc_now()
            self._conn.execute(
                """
                INSERT INTO invitations (invitation_id, workspace_id, email, role, token_hash, invited_by, expires_at, accepted_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (inv_id, workspace_id, email.lower(), role, token_hash, invited_by, expires_at, now),
            )
            self._conn.commit()
            return WorkspaceInvitation(
                invitation_id=inv_id,
                workspace_id=workspace_id,
                email=email.lower(),
                role=role,
                invited_by=invited_by,
                expires_at=expires_at,
                accepted_at=None,
                created_at=now,
            )

    def accept_invitation(
        self,
        *,
        token_hash: str,
        user_id: str,
        user_email: str,
    ) -> WorkspaceMembership | None:
        now = _utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM invitations WHERE token_hash = ? AND accepted_at IS NULL",
                (token_hash,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] <= now:
                return None
            if row["email"].lower() != user_email.lower():
                raise ValueError("Invitation email does not match authenticated user.")
            existing = self._conn.execute(
                "SELECT * FROM memberships WHERE workspace_id = ? AND user_id = ?",
                (row["workspace_id"], user_id),
            ).fetchone()
            if existing:
                mem = WorkspaceMembership(**dict(existing))
            else:
                mem_id = f"mem_{uuid.uuid4().hex[:12]}"
                self._conn.execute(
                    "INSERT INTO memberships (membership_id, workspace_id, user_id, role, created_at) VALUES (?, ?, ?, ?, ?)",
                    (mem_id, row["workspace_id"], user_id, row["role"], now),
                )
                mem = WorkspaceMembership(
                    membership_id=mem_id,
                    workspace_id=row["workspace_id"],
                    user_id=user_id,
                    role=row["role"],
                    created_at=now,
                )
            self._conn.execute(
                "UPDATE invitations SET accepted_at = ? WHERE invitation_id = ?",
                (now, row["invitation_id"]),
            )
            self._conn.commit()
            return mem

    def create_session(
        self,
        *,
        user_id: str,
        active_workspace_id: str | None,
        expires_at: str,
    ) -> dict[str, Any]:
        with self._lock:
            sid = f"ses_{uuid.uuid4().hex}"
            now = _utc_now()
            self._conn.execute(
                "INSERT INTO sessions (session_id, user_id, active_workspace_id, expires_at, revoked, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                (sid, user_id, active_workspace_id, expires_at, now),
            )
            self._conn.commit()
            return {
                "session_id": sid,
                "user_id": user_id,
                "active_workspace_id": active_workspace_id,
                "expires_at": expires_at,
                "revoked": False,
                "created_at": now,
            }

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        now = _utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE session_id = ? AND revoked = 0", (session_id,)
            ).fetchone()
        if not row or row["expires_at"] <= now:
            return None
        return dict(row)

    def set_session_workspace(self, session_id: str, workspace_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET active_workspace_id = ? WHERE session_id = ?",
                (workspace_id, session_id),
            )
            self._conn.commit()

    def revoke_session(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE sessions SET revoked = 1 WHERE session_id = ?", (session_id,))
            self._conn.commit()

    # --- Tenant-Scoped Business Entities ---

    def list_campaigns(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[Campaign]:
        return [Campaign(**c) for c in self._ws_dataset(workspace_id)["campaigns"]]

    def get_campaign(self, campaign_id: str, workspace_id: str = DEMO_WORKSPACE_ID) -> Campaign | None:
        for c in self._ws_dataset(workspace_id)["campaigns"]:
            if c["campaign_id"] == campaign_id:
                return Campaign(**c)
        return None

    def list_scopes(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[DeliveryScope]:
        rows = self._ws_dataset(workspace_id)["scopes"]
        if campaign_id is not None:
            rows = [r for r in rows if r["campaign_id"] == campaign_id]
        return [DeliveryScope(**r) for r in rows]

    def list_ads(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[AdVariant]:
        rows = self._ws_dataset(workspace_id)["ads"]
        if campaign_id is not None:
            rows = [r for r in rows if r["campaign_id"] == campaign_id]
        return [AdVariant(**r) for r in rows]

    def list_deliveries(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        rows = self._ws_dataset(workspace_id)["deliveries"]
        if campaign_id is not None:
            rows = [r for r in rows if r["campaign_id"] == campaign_id]
        return [dict(r) for r in rows]

    def list_ab_comparisons(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[ABComparison]:
        ds = self._ws_dataset(workspace_id)
        seen_cids: list[str] = []
        target_campaigns = (
            [c["campaign_id"] for c in ds["campaigns"] if c["campaign_id"] == campaign_id]
            if campaign_id
            else [c["campaign_id"] for c in ds["campaigns"]]
        )
        results: list[ABComparison] = []
        for cid in target_campaigns:
            camp = self.get_campaign(cid, workspace_id=workspace_id)
            if not camp:
                continue
            ctx = self.build_case_context(
                {
                    "case_id": f"ab_view_{cid}",
                    "campaign_id": cid,
                    "question": "",
                    "budget_usd": 100.0,
                    "objective": camp.objective,
                    "as_of": "2099-12-31",
                    "success_event": camp.success_event,
                    "secondary_metric": camp.secondary_metric,
                    "secondary_operator": camp.secondary_operator,
                    "secondary_limit_pct": camp.secondary_limit_pct,
                },
                workspace_id=workspace_id,
            )
            for comp_id, comp in ctx.get("reconstructed_ab_tests", {}).items():
                if comp_id in seen_cids:
                    continue
                seen_cids.append(comp_id)
                results.append(ABComparison(comparison_id=comp_id, campaign_id=cid, arms=comp["arms"]))
        return results

    def list_creative_observations(
        self, ad_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[CreativeObservation]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM creative_observations WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchall()
        obs = [CreativeObservation.model_validate_json(r["payload_json"]) for r in rows]
        if ad_id is not None:
            obs = [o for o in obs if o.ad_id == ad_id]
        return obs

    def save_creative_observation(
        self, obs: CreativeObservation, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO creative_observations (observation_id, workspace_id, ad_id, payload_json) VALUES (?, ?, ?, ?)",
                (obs.observation_id, workspace_id, obs.ad_id, obs.model_dump_json()),
            )
            self._conn.commit()

    def list_guardrails(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[GuardrailConfig]:
        with self._lock:
            self._seed_guardrails_for_ws_locked(workspace_id)
            rows = self._conn.execute(
                "SELECT payload_json FROM guardrails WHERE workspace_id = ? ORDER BY guardrail_id",
                (workspace_id,),
            ).fetchall()
        return [GuardrailConfig.model_validate_json(r["payload_json"]) for r in rows]

    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> GuardrailConfig | None:
        with self._lock:
            self._seed_guardrails_for_ws_locked(workspace_id)
            row = self._conn.execute(
                "SELECT payload_json FROM guardrails WHERE workspace_id = ? AND guardrail_id = ?",
                (workspace_id, guardrail_id),
            ).fetchone()
            if not row:
                return None
            g = GuardrailConfig.model_validate_json(row["payload_json"])
            if g.locked and enabled is False:
                raise ValueError(f"Mandatory safety guardrail '{guardrail_id}' cannot be disabled.")
            if guardrail_id == "gr_secondary" and parameters and parameters.get("allow_pending_without_bound"):
                raise ValueError("Mandatory secondary eligibility check cannot be bypassed via 'allow_pending_without_bound'.")
            updated = g.model_copy(
                update={
                    "enabled": enabled if enabled is not None else g.enabled,
                    "parameters": {**g.parameters, **(parameters or {})},
                }
            )
            self._conn.execute(
                "UPDATE guardrails SET payload_json = ? WHERE workspace_id = ? AND guardrail_id = ?",
                (updated.model_dump_json(), workspace_id, guardrail_id),
            )
            self._conn.commit()
            return updated

    def list_demo_requests(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM imported_requests WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchall()
        imported = [json.loads(r["payload_json"]) for r in rows]
        return [dict(r) for r in self._ws_dataset(workspace_id)["demo_requests"]] + imported

    def get_demo_request(
        self, case_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any] | None:
        for r in self.list_demo_requests(workspace_id=workspace_id):
            if r["case_id"] == case_id:
                return dict(r)
        return None

    def save_imported_requests(
        self, rows: list[dict[str, Any]], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> int:
        with self._lock:
            added = 0
            for r in rows:
                cid = str(r["case_id"])
                self._conn.execute(
                    "INSERT OR REPLACE INTO imported_requests (workspace_id, case_id, payload_json) VALUES (?, ?, ?)",
                    (workspace_id, cid, json.dumps(r)),
                )
                added += 1
            self._conn.commit()
            return added

    def save_imported_evidence(
        self, records: list[dict[str, Any]], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> int:
        with self._lock:
            ds = self._ws_dataset(workspace_id)
            snapshot = {
                k: [dict(item) for item in ds[k]]
                for k in ("campaigns", "scopes", "ads", "deliveries", "outcome_reports", "secondary_reports")
            }
            try:
                count = 0
                for rec in records:
                    rtype = str(rec["record_type"])
                    rkey = f"{rtype}:{rec['record_id']}"
                    payload = rec["payload"]
                    self._conn.execute(
                        "INSERT OR REPLACE INTO imported_evidence (workspace_id, record_key, record_type, payload_json) VALUES (?, ?, ?, ?)",
                        (workspace_id, rkey, rtype, json.dumps(payload)),
                    )
                    self._apply_evidence_record_locked(workspace_id, rtype, payload)
                    count += 1
                self._conn.commit()
                return count
            except Exception:
                self._conn.rollback()
                for k, orig in snapshot.items():
                    ds[k] = orig
                raise

    def record_import_history(
        self, entry: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO import_history (workspace_id, payload_json, created_at) VALUES (?, ?, ?)",
                (workspace_id, json.dumps(entry), str(entry.get("created_at", ""))),
            )
            self._conn.commit()

    def list_import_history(
        self, limit: int = 50, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM import_history WHERE workspace_id = ? ORDER BY id DESC LIMIT ?",
                (workspace_id, limit),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def get_state_revision(
        self, campaign_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, str]:
        guardrails = [g.model_dump() for g in self.list_guardrails(workspace_id=workspace_id)]
        observations = [o.model_dump() for o in self.list_creative_observations(workspace_id=workspace_id)]
        ds = self._ws_dataset(workspace_id)
        ev_payload = {
            "campaign": [c for c in ds["campaigns"] if c.get("campaign_id") == campaign_id],
            "scopes": [s for s in ds["scopes"] if s.get("campaign_id") == campaign_id],
            "ads": [a for a in ds["ads"] if a.get("campaign_id") == campaign_id],
            "deliveries": [d for d in ds["deliveries"] if d.get("campaign_id") == campaign_id],
            "ad_limits": ds["ad_limits"],
            "outcome_reports": ds["outcome_reports"],
            "secondary_reports": ds["secondary_reports"],
            "video_segments": ds["video_segments"],
            "ab_tests": ds["ab_tests"],
        }
        return {
            "guardrails_hash": hashlib.sha256(json.dumps(guardrails, sort_keys=True).encode()).hexdigest()[:12],
            "observations_hash": hashlib.sha256(json.dumps(observations, sort_keys=True).encode()).hexdigest()[:12],
            "evidence_hash": hashlib.sha256(json.dumps(ev_payload, sort_keys=True).encode()).hexdigest()[:12],
        }

    def build_case_context(
        self, request: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any]:
        cid = str(request["campaign_id"])
        camp = self.get_campaign(cid, workspace_id=workspace_id)
        brief = {
            "campaign_id": cid,
            "file": f"{cid}.md",
            "title": camp.title if camp else cid,
            "content": camp.brief_content if camp else "",
        }
        ds = self._ws_dataset(workspace_id)
        obs_by_sha = {o.sha256: o.observation_text for o in self.list_creative_observations(workspace_id=workspace_id)}
        return build_case_context_from_records(
            request,
            campaign_brief=brief,
            scopes=ds["scopes"],
            ads=ds["ads"],
            deliveries=ds["deliveries"],
            ad_limits=ds["ad_limits"],
            outcome_reports=ds["outcome_reports"],
            secondary_reports=ds["secondary_reports"],
            video_segments=ds["video_segments"],
            ab_tests=ds["ab_tests"],
            media_observations_by_sha=obs_by_sha,
        )

    def save_decision_fenced(
        self,
        decision: OptimizationDecision,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        fence_token: int,
    ) -> bool:
        now_iso = _utc_now()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT owner_id, fence_token, status FROM inflight_requests
                WHERE workspace_id = ? AND request_fingerprint = ?
                """,
                (workspace_id, fingerprint),
            ).fetchone()
            if (
                not row
                or row["owner_id"] != owner_id
                or int(row["fence_token"] or 0) != fence_token
                or row["status"] != "running"
            ):
                return False
            self._conn.execute(
                """
                INSERT OR REPLACE INTO decisions
                (decision_id, workspace_id, case_id, request_fingerprint, validation_passed, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.decision_id,
                    workspace_id,
                    decision.case_id,
                    decision.request_fingerprint,
                    1 if decision.validation_passed else 0,
                    decision.model_dump_json(),
                    decision.created_at,
                ),
            )
            self._conn.execute(
                """
                UPDATE inflight_requests
                SET status = 'completed', decision_id = ?, error_message = NULL, updated_at = ?
                WHERE workspace_id = ? AND request_fingerprint = ?
                  AND owner_id = ? AND fence_token = ?
                """,
                (decision.decision_id, now_iso, workspace_id, fingerprint, owner_id, fence_token),
            )
            self._conn.commit()
            return True

    def save_decision(
        self, decision: OptimizationDecision, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO decisions
                (decision_id, workspace_id, case_id, request_fingerprint, validation_passed, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.decision_id,
                    workspace_id,
                    decision.case_id,
                    decision.request_fingerprint,
                    1 if decision.validation_passed else 0,
                    decision.model_dump_json(),
                    decision.created_at,
                ),
            )
            self._conn.commit()

    def get_decision(
        self, decision_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> OptimizationDecision | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM decisions WHERE decision_id = ? AND workspace_id = ?",
                (decision_id, workspace_id),
            ).fetchone()
        return OptimizationDecision.model_validate_json(row["payload_json"]) if row else None

    def get_decision_by_fingerprint(
        self, fingerprint: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> OptimizationDecision | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT payload_json FROM decisions
                WHERE request_fingerprint = ? AND workspace_id = ? AND validation_passed = 1
                ORDER BY created_at DESC LIMIT 1
                """,
                (fingerprint, workspace_id),
            ).fetchone()
        return OptimizationDecision.model_validate_json(row["payload_json"]) if row else None

    def list_decisions(
        self, limit: int = 50, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[OptimizationDecision]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM decisions WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ?",
                (workspace_id, limit),
            ).fetchall()
        return [OptimizationDecision.model_validate_json(r["payload_json"]) for r in rows]

    def append_ai_usage(
        self, entry: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO ai_usage_ledger (workspace_id, attempt_id, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (
                    workspace_id,
                    str(entry.get("attempt_id", "")),
                    json.dumps(entry, ensure_ascii=False),
                    str(entry.get("timestamp_utc", "")),
                ),
            )
            self._conn.commit()

    def list_ai_usage(
        self, limit: int = 100, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM ai_usage_ledger WHERE workspace_id = ? ORDER BY id DESC LIMIT ?",
                (workspace_id, limit),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    # --- Durable AI Governance, Quotas, Reservations & Provider Health ---

    def _get_or_init_quota_locked(
        self,
        workspace_id: str,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM ai_quotas WHERE workspace_id = ?", (workspace_id,)).fetchone()
        if row:
            d = dict(row)
            d["allow_unpriced_models"] = bool(d["allow_unpriced_models"])
            return d
        now = _utc_now()
        q = {
            "workspace_id": workspace_id,
            "max_api_calls": default_calls,
            "max_total_tokens": default_tokens,
            "max_cost_usd": default_cost_usd,
            "max_concurrent_requests": 4,
            "rate_limit_per_minute": 30,
            "allow_unpriced_models": False,
            "updated_at": now,
        }
        self._conn.execute(
            """
            INSERT INTO ai_quotas (workspace_id, max_api_calls, max_total_tokens, max_cost_usd,
                max_concurrent_requests, rate_limit_per_minute, allow_unpriced_models, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                workspace_id, q["max_api_calls"], q["max_total_tokens"], q["max_cost_usd"],
                q["max_concurrent_requests"], q["rate_limit_per_minute"], 0, now,
            ),
        )
        self._conn.commit()
        return q

    def get_ai_quota(
        self,
        workspace_id: str = DEMO_WORKSPACE_ID,
        *,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        with self._lock:
            return self._get_or_init_quota_locked(workspace_id, default_calls, default_tokens, default_cost_usd)

    def update_ai_quota(
        self,
        workspace_id: str,
        updates: dict[str, Any],
        *,
        global_max_calls: int = 25,
        global_max_tokens: int = 120000,
        global_max_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        with self._lock:
            q = self._get_or_init_quota_locked(workspace_id, global_max_calls, global_max_tokens, global_max_cost_usd)
            if updates.get("max_api_calls") is not None:
                if int(updates["max_api_calls"]) > global_max_calls:
                    raise ValueError(f"max_api_calls cannot exceed global cap ({global_max_calls}).")
                q["max_api_calls"] = int(updates["max_api_calls"])
            if updates.get("max_total_tokens") is not None:
                if int(updates["max_total_tokens"]) > global_max_tokens:
                    raise ValueError(f"max_total_tokens cannot exceed global cap ({global_max_tokens}).")
                q["max_total_tokens"] = int(updates["max_total_tokens"])
            if updates.get("max_cost_usd") is not None:
                if float(updates["max_cost_usd"]) > global_max_cost_usd + 1e-9:
                    raise ValueError(f"max_cost_usd cannot exceed global cap (${global_max_cost_usd:.4f}).")
                q["max_cost_usd"] = float(updates["max_cost_usd"])
            for k in ("max_concurrent_requests", "rate_limit_per_minute"):
                if updates.get(k) is not None:
                    q[k] = int(updates[k])
            if updates.get("allow_unpriced_models") is not None:
                q["allow_unpriced_models"] = bool(updates["allow_unpriced_models"])
            q["updated_at"] = _utc_now()
            self._conn.execute(
                """
                UPDATE ai_quotas SET max_api_calls=?, max_total_tokens=?, max_cost_usd=?,
                    max_concurrent_requests=?, rate_limit_per_minute=?, allow_unpriced_models=?, updated_at=?
                WHERE workspace_id=?
                """,
                (
                    q["max_api_calls"], q["max_total_tokens"], q["max_cost_usd"],
                    q["max_concurrent_requests"], q["rate_limit_per_minute"],
                    1 if q["allow_unpriced_models"] else 0, q["updated_at"], workspace_id,
                ),
            )
            self._conn.commit()
            return q

    def _compute_usage_locked(self, workspace_id: str, q: dict[str, Any]) -> dict[str, Any]:
        rows = self._conn.execute(
            "SELECT * FROM ai_reservations WHERE workspace_id = ? ORDER BY created_at DESC",
            (workspace_id,),
        ).fetchall()
        used_calls = 0
        used_tokens = 0
        used_cost = 0.0
        res_calls = 0
        res_tokens = 0
        res_cost = 0.0
        unknown_liab = 0.0
        recent: list[dict[str, Any]] = []
        one_min_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat()
        recent_minute_calls = 0

        for idx, r in enumerate(rows):
            d = dict(r)
            if idx < 20:
                recent.append(d)
            if d["created_at"] >= one_min_ago and d["status"] != "released":
                recent_minute_calls += 1
            st = d["status"]
            if st == "reserved":
                res_calls += 1
                res_tokens += int(d["est_tokens"])
                res_cost += float(d["est_cost_usd"])
            elif st in ("settled", "failed_unknown", "unknown_liability"):
                used_calls += 1
                used_tokens += int(d["actual_tokens"] if d["actual_tokens"] is not None else d["est_tokens"])
                if d["actual_cost_usd"] is not None:
                    used_cost += float(d["actual_cost_usd"])
                else:
                    unknown_liab += float(d["est_cost_usd"])

        eff_calls = used_calls + res_calls
        eff_tokens = used_tokens + res_tokens
        eff_cost = used_cost + res_cost + unknown_liab
        return {
            "workspace_id": workspace_id,
            "quotas": q,
            "used_calls": used_calls,
            "used_tokens": used_tokens,
            "used_cost_usd": round(used_cost, 6),
            "reserved_calls": res_calls,
            "reserved_tokens": res_tokens,
            "reserved_cost_usd": round(res_cost, 6),
            "unknown_cost_liability_usd": round(unknown_liab, 6),
            "remaining_calls": max(0, q["max_api_calls"] - eff_calls),
            "remaining_tokens": max(0, q["max_total_tokens"] - eff_tokens),
            "remaining_cost_usd": round(max(0.0, q["max_cost_usd"] - eff_cost), 6),
            "recent_minute_calls": recent_minute_calls,
            "recent_reservations": recent,
        }

    def reserve_ai_budget(
        self,
        *,
        workspace_id: str,
        request_id: str,
        provider: str,
        model: str,
        est_tokens: int,
        est_cost_usd: float,
        global_max_calls: int = 25,
        global_max_tokens: int = 120000,
        global_max_cost_usd: float = 0.50,
        global_max_concurrent: int = 8,
        global_rate_limit_per_minute: int = 60,
    ) -> dict[str, Any]:
        from datetime import datetime, timedelta, timezone
        from backend.engine.governor import BudgetLimitReached

        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM ai_reservations WHERE workspace_id = ? AND request_id = ?",
                (workspace_id, request_id),
            ).fetchone()
            if existing:
                return dict(existing)

            # Global concurrency & rate-limit enforcement across all workspaces
            global_reserved = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM ai_reservations WHERE status = 'reserved'"
                ).fetchone()["cnt"]
            )
            if global_reserved >= global_max_concurrent:
                raise BudgetLimitReached("Global max_concurrent_ai_requests reached.")

            minute_cutoff = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
            global_recent = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM ai_reservations WHERE created_at >= ?",
                    (minute_cutoff,),
                ).fetchone()["cnt"]
            )
            if global_recent >= global_rate_limit_per_minute:
                raise BudgetLimitReached("Global rate_limit_per_minute exceeded.")

            q = self._get_or_init_quota_locked(workspace_id, global_max_calls, global_max_tokens, global_max_cost_usd)
            summary = self._compute_usage_locked(workspace_id, q)

            if summary["reserved_calls"] >= q["max_concurrent_requests"]:
                raise BudgetLimitReached("Workspace max_concurrent_requests reached.")
            if summary["recent_minute_calls"] >= q["rate_limit_per_minute"]:
                raise BudgetLimitReached("Workspace rate_limit_per_minute exceeded.")

            eff_calls = summary["used_calls"] + summary["reserved_calls"] + 1
            eff_tokens = summary["used_tokens"] + summary["reserved_tokens"] + est_tokens
            eff_cost = summary["used_cost_usd"] + summary["reserved_cost_usd"] + summary["unknown_cost_liability_usd"] + est_cost_usd

            if eff_calls > min(q["max_api_calls"], global_max_calls):
                raise BudgetLimitReached("Workspace/global max_api_calls budget reached.")
            if eff_tokens > min(q["max_total_tokens"], global_max_tokens):
                raise BudgetLimitReached("Workspace/global max_total_tokens budget reached.")
            if eff_cost > min(q["max_cost_usd"], global_max_cost_usd) + 1e-9:
                raise BudgetLimitReached("Workspace/global max_cost_usd budget reached.")

            rid = f"res_{uuid.uuid4().hex[:14]}"
            now = _utc_now()
            rec = {
                "reservation_id": rid,
                "workspace_id": workspace_id,
                "request_id": request_id,
                "provider": provider,
                "model": model,
                "est_tokens": est_tokens,
                "est_cost_usd": est_cost_usd,
                "actual_tokens": None,
                "actual_cost_usd": None,
                "status": "reserved",
                "created_at": now,
                "settled_at": None,
            }
            self._conn.execute(
                """
                INSERT INTO ai_reservations (reservation_id, workspace_id, request_id, provider, model,
                    est_tokens, est_cost_usd, actual_tokens, actual_cost_usd, status, created_at, settled_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'reserved', ?, NULL)
                """,
                (rid, workspace_id, request_id, provider, model, est_tokens, est_cost_usd, now),
            )
            self._conn.commit()
            return rec

    def settle_ai_reservation(
        self,
        *,
        reservation_id: str,
        actual_tokens: int | None,
        actual_cost_usd: float | None,
        status: str = "settled",
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM ai_reservations WHERE reservation_id = ?", (reservation_id,)
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            if d["status"] != "reserved":
                return d
            now = _utc_now()
            self._conn.execute(
                "UPDATE ai_reservations SET actual_tokens=?, actual_cost_usd=?, status=?, settled_at=? WHERE reservation_id=?",
                (actual_tokens, actual_cost_usd, status, now, reservation_id),
            )
            self._conn.commit()
            d.update({"actual_tokens": actual_tokens, "actual_cost_usd": actual_cost_usd, "status": status, "settled_at": now})
            return d

    def reconcile_stale_reservations(self, max_age_seconds: int = 300) -> int:
        from datetime import datetime, timedelta, timezone

        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max_age_seconds)).isoformat()
        now = _utc_now()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE ai_reservations
                SET status = 'unknown_liability', settled_at = ?
                WHERE status = 'reserved' AND created_at < ?
                """,
                (now, cutoff),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def get_ai_usage_summary(
        self,
        workspace_id: str = DEMO_WORKSPACE_ID,
        *,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        with self._lock:
            q = self._get_or_init_quota_locked(workspace_id, default_calls, default_tokens, default_cost_usd)
            return self._compute_usage_locked(workspace_id, q)

    def list_provider_health(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM ai_provider_health").fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            d["probe_in_flight"] = bool(d.get("probe_in_flight", 0))
            out[r["provider_id"]] = d
        return out

    def save_provider_health(self, provider_id: str, state: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO ai_provider_health
                (provider_id, state, failure_count, last_failure_at, opened_until, probe_in_flight, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    provider_id,
                    str(state.get("state", "closed")),
                    int(state.get("failure_count", 0)),
                    state.get("last_failure_at"),
                    state.get("opened_until"),
                    1 if state.get("probe_in_flight") else 0,
                    str(state.get("updated_at") or _utc_now()),
                ),
            )
            self._conn.commit()

    def try_acquire_circuit_probe(
        self, provider_id: str, cooldown_seconds: float = 30.0
    ) -> tuple[bool, str]:
        from datetime import datetime, timezone

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM ai_provider_health WHERE provider_id = ?", (provider_id,)
            ).fetchone()
            if not row:
                self._conn.execute(
                    """
                    INSERT INTO ai_provider_health
                    (provider_id, state, failure_count, last_failure_at, opened_until, probe_in_flight, updated_at)
                    VALUES (?, 'closed', 0, NULL, NULL, 0, ?)
                    """,
                    (provider_id, now_iso),
                )
                self._conn.commit()
                return True, "closed"

            st = str(row["state"])
            if st == "closed":
                return True, "closed"

            opened_until_str = row["opened_until"]
            if st == "open":
                if opened_until_str:
                    try:
                        if now_dt < datetime.fromisoformat(opened_until_str):
                            return False, "open"
                    except ValueError:
                        pass
                # Cooldown elapsed -> atomically claim half-open probe
                self._conn.execute(
                    """
                    UPDATE ai_provider_health
                    SET state = 'half_open', probe_in_flight = 1, updated_at = ?
                    WHERE provider_id = ?
                    """,
                    (now_iso, provider_id),
                )
                self._conn.commit()
                return True, "half_open"

            # half_open
            if not row["probe_in_flight"]:
                self._conn.execute(
                    "UPDATE ai_provider_health SET probe_in_flight = 1, updated_at = ? WHERE provider_id = ?",
                    (now_iso, provider_id),
                )
                self._conn.commit()
                return True, "half_open"
            return False, "half_open"

    def record_circuit_outcome(
        self,
        provider_id: str,
        *,
        success: bool,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ) -> dict[str, Any]:
        from datetime import datetime, timedelta, timezone

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM ai_provider_health WHERE provider_id = ?", (provider_id,)
            ).fetchone()
            cur = dict(row) if row else {
                "provider_id": provider_id,
                "state": "closed",
                "failure_count": 0,
                "last_failure_at": None,
                "opened_until": None,
                "probe_in_flight": 0,
                "updated_at": now_iso,
            }
            if success:
                nxt = {
                    "provider_id": provider_id,
                    "state": "closed",
                    "failure_count": 0,
                    "last_failure_at": None,
                    "opened_until": None,
                    "probe_in_flight": False,
                    "updated_at": now_iso,
                }
            else:
                fails = int(cur.get("failure_count", 0)) + 1
                opened = fails >= failure_threshold
                opened_until = (now_dt + timedelta(seconds=cooldown_seconds)).isoformat() if opened else None
                nxt = {
                    "provider_id": provider_id,
                    "state": "open" if opened else "closed",
                    "failure_count": fails,
                    "last_failure_at": now_iso,
                    "opened_until": opened_until,
                    "probe_in_flight": False,
                    "updated_at": now_iso,
                }
            self._conn.execute(
                """
                INSERT OR REPLACE INTO ai_provider_health
                (provider_id, state, failure_count, last_failure_at, opened_until, probe_in_flight, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    provider_id,
                    nxt["state"],
                    nxt["failure_count"],
                    nxt["last_failure_at"],
                    nxt["opened_until"],
                    0,
                    now_iso,
                ),
            )
            self._conn.commit()
            return nxt

    def acquire_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        ttl_seconds: int = 60,
    ) -> dict[str, Any]:
        from datetime import datetime, timedelta, timezone

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + timedelta(seconds=ttl_seconds)).isoformat()
        with self._lock:
            for attempt in range(2):
                row = self._conn.execute(
                    "SELECT * FROM inflight_requests WHERE workspace_id = ? AND request_fingerprint = ?",
                    (workspace_id, fingerprint),
                ).fetchone()
                if row:
                    d = dict(row)
                    expired = False
                    try:
                        expired = now_dt >= datetime.fromisoformat(d["expires_at"])
                    except ValueError:
                        expired = True
                    if d["status"] == "running" and not expired and d["owner_id"] != owner_id:
                        return {"acquired": False, "role": "follower", **d}
                    # Expired, completed, failed, or re-entrant owner -> atomically increment fence_token
                    new_fence = int(d.get("fence_token") or 0) + 1
                    self._conn.execute(
                        """
                        UPDATE inflight_requests
                        SET owner_id = ?, status = 'running', decision_id = NULL, error_message = NULL,
                            fence_token = ?, created_at = ?, expires_at = ?, updated_at = ?
                        WHERE workspace_id = ? AND request_fingerprint = ?
                        """,
                        (owner_id, new_fence, now_iso, exp_iso, now_iso, workspace_id, fingerprint),
                    )
                    self._conn.commit()
                    return {
                        "acquired": True,
                        "role": "leader",
                        "workspace_id": workspace_id,
                        "request_fingerprint": fingerprint,
                        "owner_id": owner_id,
                        "status": "running",
                        "fence_token": new_fence,
                        "decision_id": None,
                        "error_message": None,
                        "expires_at": exp_iso,
                    }
                try:
                    self._conn.execute(
                        """
                        INSERT INTO inflight_requests
                        (workspace_id, request_fingerprint, owner_id, status, decision_id, error_message, fence_token, created_at, expires_at, updated_at)
                        VALUES (?, ?, ?, 'running', NULL, NULL, 1, ?, ?, ?)
                        """,
                        (workspace_id, fingerprint, owner_id, now_iso, exp_iso, now_iso),
                    )
                    self._conn.commit()
                    return {
                        "acquired": True,
                        "role": "leader",
                        "workspace_id": workspace_id,
                        "request_fingerprint": fingerprint,
                        "owner_id": owner_id,
                        "status": "running",
                        "fence_token": 1,
                        "decision_id": None,
                        "error_message": None,
                        "expires_at": exp_iso,
                    }
                except sqlite3.IntegrityError:
                    self._conn.rollback()
                    if attempt == 1:
                        raise
            raise RuntimeError("Failed to acquire inflight lock")

    def renew_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        fence_token: int,
        ttl_seconds: int = 60,
    ) -> bool:
        from datetime import datetime, timedelta, timezone

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + timedelta(seconds=ttl_seconds)).isoformat()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE inflight_requests
                SET expires_at = ?, updated_at = ?
                WHERE workspace_id = ? AND request_fingerprint = ?
                  AND owner_id = ? AND fence_token = ? AND status = 'running'
                """,
                (exp_iso, now_iso, workspace_id, fingerprint, owner_id, fence_token),
            )
            self._conn.commit()
            return int(cur.rowcount or 0) == 1

    def complete_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        status: str,
        fence_token: int | None = None,
        decision_id: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        now_iso = _utc_now()
        with self._lock:
            if fence_token is not None:
                cur = self._conn.execute(
                    """
                    UPDATE inflight_requests
                    SET status = ?, decision_id = ?, error_message = ?, updated_at = ?
                    WHERE workspace_id = ? AND request_fingerprint = ?
                      AND owner_id = ? AND fence_token = ?
                    """,
                    (status, decision_id, error_message, now_iso, workspace_id, fingerprint, owner_id, fence_token),
                )
            else:
                cur = self._conn.execute(
                    """
                    UPDATE inflight_requests
                    SET status = ?, decision_id = ?, error_message = ?, updated_at = ?
                    WHERE workspace_id = ? AND request_fingerprint = ? AND owner_id = ?
                    """,
                    (status, decision_id, error_message, now_iso, workspace_id, fingerprint, owner_id),
                )
            self._conn.commit()
            return int(cur.rowcount or 0) == 1


_DEFAULT_ADAPTER: LocalStorageAdapter | None = None


def get_default_adapter() -> LocalStorageAdapter:
    global _DEFAULT_ADAPTER
    if _DEFAULT_ADAPTER is None:
        from backend.config import get_settings

        settings = get_settings()
        _DEFAULT_ADAPTER = LocalStorageAdapter(
            db_path=settings.local_db_path,
            seed_demo=(settings.execution_mode == "demo"),
        )
    return _DEFAULT_ADAPTER
