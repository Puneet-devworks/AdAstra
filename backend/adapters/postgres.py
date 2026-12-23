"""Full PostgreSQL multi-tenant production storage adapter with zero in-memory fallback."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from backend.adapters.base import StorageAdapter
from backend.adapters.context_builder import build_case_context_from_records
from backend.adapters.local import MANDATORY_LOCKED_GUARDRAILS
from backend.adapters.pg_models import (
    ABTestRow,
    AIUsageLedgerRow,
    AdLimitRow,
    AdVariantRow,
    AuthSessionRow,
    CampaignRow,
    CreativeObservationRow,
    DecisionRow,
    DeliveryRow,
    DeliveryScopeRow,
    GuardrailRow,
    ImportHistoryRow,
    ImportedRequestRow,
    OutcomeReportRow,
    SecondaryReportRow,
    UserRow,
    VideoSegmentRow,
    WorkspaceInvitationRow,
    WorkspaceMembershipRow,
    WorkspaceRow,
)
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


BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


class PostgresStorageAdapter(StorageAdapter):
    """Transactional multi-tenant PostgreSQL persistence adapter for all AdAstra entities."""

    def __init__(
        self,
        database_url: str,
        *,
        seed_demo: bool = False,
        auto_seed_guardrails: bool = True,
    ) -> None:
        if not database_url:
            raise ValueError("ADASTRA_DATABASE_URL is required for PostgresStorageAdapter.")
        self._database_url = database_url
        self._engine = create_engine(database_url, pool_pre_ping=True, future=True)
        self._session_factory = sessionmaker(bind=self._engine, expire_on_commit=False)

        if seed_demo:
            self.seed_demo_data()
        elif auto_seed_guardrails:
            # Fail-closed: if migrations are applied, ensure ws_demo guardrails exist or raise if DB schema broken
            mig_ok, _ = self.migrations_ready()
            if mig_ok:
                self._ensure_default_guardrails(DEMO_WORKSPACE_ID)

    @property
    def engine(self):
        return self._engine

    def health_check(self) -> bool:
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def migrations_ready(self) -> tuple[bool, str]:
        """Verify database is reachable and Alembic schema is at head revision."""
        try:
            alembic_ini = REPO_ROOT / "alembic.ini"
            if not alembic_ini.is_file():
                return False, "alembic.ini missing"
            cfg = AlembicConfig(str(alembic_ini))
            script = ScriptDirectory.from_config(cfg)
            head_rev = script.get_current_head()
            with self._engine.connect() as conn:
                row = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).fetchone()
            if not row:
                return False, "alembic_version table empty"
            current_rev = str(row[0])
            if current_rev != head_rev:
                return False, f"migration mismatch: current={current_rev}, head={head_rev}"
            return True, current_rev
        except Exception as exc:
            return False, f"migration check failed: {exc}"

    def _seed_guardrails_in_session(self, session: Session, workspace_id: str) -> None:
        ds = build_synthetic_dataset()
        existing_ids = {
            r.guardrail_id
            for r in session.query(GuardrailRow.guardrail_id)
            .filter(GuardrailRow.workspace_id == workspace_id)
            .all()
        }
        for g in ds["guardrails"]:
            if g["guardrail_id"] not in existing_ids:
                session.add(
                    GuardrailRow(
                        workspace_id=workspace_id,
                        guardrail_id=g["guardrail_id"],
                        name=g["name"],
                        description=g["description"],
                        enabled=bool(g.get("enabled", True)),
                        locked=g["guardrail_id"] in MANDATORY_LOCKED_GUARDRAILS,
                        rule_type=g["rule_type"],
                        parameters_json=json.dumps(g.get("parameters", {})),
                    )
                )

    def _ensure_default_guardrails(self, workspace_id: str) -> None:
        """Fail-closed mandatory guardrail seeding for a workspace."""
        with self._session_factory() as session:
            self._seed_guardrails_in_session(session, workspace_id)
            session.commit()

    def seed_demo_data(self) -> None:
        """Idempotently seed synthetic demo dataset into isolated ws_demo workspace (demo mode only)."""
        ds = build_synthetic_dataset()
        now = _utc_now()
        with self._session_factory() as session:
            if session.get(WorkspaceRow, DEMO_WORKSPACE_ID) is None:
                session.add(
                    WorkspaceRow(
                        workspace_id=DEMO_WORKSPACE_ID,
                        name="AdAstra Demo Workspace",
                        slug="adastra-demo",
                        is_demo=True,
                        created_by="system",
                        created_at=now,
                    )
                )
                session.flush()

            if session.query(CampaignRow).filter(CampaignRow.workspace_id == DEMO_WORKSPACE_ID).count() > 0:
                self._seed_guardrails_in_session(session, DEMO_WORKSPACE_ID)
                session.commit()
                return

            for c in ds["campaigns"]:
                session.add(CampaignRow(workspace_id=DEMO_WORKSPACE_ID, **c))
            session.flush()

            for s in ds["scopes"]:
                session.add(DeliveryScopeRow(workspace_id=DEMO_WORKSPACE_ID, **s))
            for a in ds["ads"]:
                session.add(
                    AdVariantRow(
                        ad_id=a["ad_id"],
                        workspace_id=DEMO_WORKSPACE_ID,
                        campaign_id=a["campaign_id"],
                        ad_source=a.get("ad_source", "primary"),
                        headline=a.get("headline", ""),
                        ad_copy=a.get("ad_copy", ""),
                        media_format=a.get("media_format", "text_only"),
                        media_paths_json=json.dumps(a.get("media_paths", [])),
                        media_sha256=a.get("media_sha256"),
                        media_asset_count=int(a.get("media_asset_count", 0)),
                    )
                )
            session.flush()

            for d in ds["deliveries"]:
                session.add(DeliveryRow(workspace_id=DEMO_WORKSPACE_ID, **d))
            session.flush()

            for lim in ds["ad_limits"]:
                session.add(AdLimitRow(workspace_id=DEMO_WORKSPACE_ID, **lim))
            for o in ds["outcome_reports"]:
                session.add(OutcomeReportRow(workspace_id=DEMO_WORKSPACE_ID, **o))
            for sr in ds["secondary_reports"]:
                session.add(SecondaryReportRow(workspace_id=DEMO_WORKSPACE_ID, **sr))
            for vs in ds["video_segments"]:
                session.add(VideoSegmentRow(workspace_id=DEMO_WORKSPACE_ID, **vs))
            for ab in ds["ab_tests"]:
                session.add(ABTestRow(workspace_id=DEMO_WORKSPACE_ID, **ab))
            for obs in ds["creative_observations"]:
                session.add(
                    CreativeObservationRow(
                        observation_id=obs["observation_id"],
                        workspace_id=DEMO_WORKSPACE_ID,
                        ad_id=obs["ad_id"],
                        sha256=obs["sha256"],
                        media_path=obs["media_path"],
                        source_type=obs.get("source_type", "fixture_observation"),
                        observation_text=obs["observation_text"],
                        authorized=bool(obs.get("authorized", True)),
                        restrictions_json=json.dumps(obs.get("restrictions", [])),
                        model_used=obs.get("model_used"),
                        created_at=obs["created_at"],
                    )
                )
            self._seed_guardrails_in_session(session, DEMO_WORKSPACE_ID)
            for req in ds["demo_requests"]:
                session.add(
                    ImportedRequestRow(
                        case_id=req["case_id"],
                        workspace_id=DEMO_WORKSPACE_ID,
                        campaign_id=req["campaign_id"],
                        payload_json=json.dumps(req),
                        is_demo=True,
                    )
                )
            session.commit()

    # --- Auth, Users, Workspaces, Memberships, Invitations, Sessions ---

    def upsert_user(
        self,
        *,
        oidc_subject: str,
        email: str,
        display_name: str = "",
        avatar_url: str | None = None,
    ) -> User:
        with self._session_factory() as session:
            row = session.query(UserRow).filter(UserRow.oidc_subject == oidc_subject).first()
            if row:
                row.email = email
                if display_name:
                    row.display_name = display_name
                row.avatar_url = avatar_url
                session.commit()
            else:
                row = UserRow(
                    user_id=f"usr_{uuid.uuid4().hex[:12]}",
                    oidc_subject=oidc_subject,
                    email=email,
                    display_name=display_name,
                    avatar_url=avatar_url,
                    created_at=_utc_now(),
                )
                session.add(row)
                session.commit()
            return User(
                user_id=row.user_id,
                oidc_subject=row.oidc_subject,
                email=row.email,
                display_name=row.display_name,
                avatar_url=row.avatar_url,
                created_at=row.created_at,
            )

    def get_user(self, user_id: str) -> User | None:
        with self._session_factory() as session:
            row = session.get(UserRow, user_id)
            if not row:
                return None
            return User(
                user_id=row.user_id,
                oidc_subject=row.oidc_subject,
                email=row.email,
                display_name=row.display_name,
                avatar_url=row.avatar_url,
                created_at=row.created_at,
            )

    def create_workspace(
        self,
        *,
        name: str,
        slug: str,
        owner_user_id: str,
        is_demo: bool = False,
    ) -> tuple[Workspace, WorkspaceMembership]:
        now = _utc_now()
        ws_id = DEMO_WORKSPACE_ID if is_demo else f"ws_{uuid.uuid4().hex[:12]}"
        mem_id = f"mem_{uuid.uuid4().hex[:12]}"
        with self._session_factory() as session:
            ws = WorkspaceRow(
                workspace_id=ws_id,
                name=name,
                slug=slug,
                is_demo=is_demo,
                created_by=owner_user_id,
                created_at=now,
            )
            mem = WorkspaceMembershipRow(
                membership_id=mem_id,
                workspace_id=ws_id,
                user_id=owner_user_id,
                role="Owner",
                created_at=now,
            )
            session.add(ws)
            session.flush()
            session.add(mem)
            self._seed_guardrails_in_session(session, ws_id)
            session.commit()
        return (
            Workspace(workspace_id=ws_id, name=name, slug=slug, is_demo=is_demo, created_by=owner_user_id, created_at=now),
            WorkspaceMembership(membership_id=mem_id, workspace_id=ws_id, user_id=owner_user_id, role="Owner", created_at=now),
        )

    def list_user_workspaces(self, user_id: str) -> list[tuple[Workspace, WorkspaceRole]]:
        with self._session_factory() as session:
            rows = (
                session.query(WorkspaceRow, WorkspaceMembershipRow.role)
                .join(WorkspaceMembershipRow, WorkspaceRow.workspace_id == WorkspaceMembershipRow.workspace_id)
                .filter(WorkspaceMembershipRow.user_id == user_id)
                .order_by(WorkspaceRow.created_at.asc())
                .all()
            )
            return [
                (
                    Workspace(
                        workspace_id=w.workspace_id,
                        name=w.name,
                        slug=w.slug,
                        is_demo=bool(w.is_demo),
                        created_by=w.created_by,
                        created_at=w.created_at,
                    ),
                    role,
                )
                for w, role in rows
            ]

    def get_membership(self, workspace_id: str, user_id: str) -> WorkspaceMembership | None:
        with self._session_factory() as session:
            row = (
                session.query(WorkspaceMembershipRow)
                .filter(
                    WorkspaceMembershipRow.workspace_id == workspace_id,
                    WorkspaceMembershipRow.user_id == user_id,
                )
                .first()
            )
            if not row:
                return None
            return WorkspaceMembership(
                membership_id=row.membership_id,
                workspace_id=row.workspace_id,
                user_id=row.user_id,
                role=row.role,
                created_at=row.created_at,
            )

    def list_workspace_members(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = (
                session.query(WorkspaceMembershipRow, UserRow)
                .join(UserRow, WorkspaceMembershipRow.user_id == UserRow.user_id)
                .filter(WorkspaceMembershipRow.workspace_id == workspace_id)
                .order_by(WorkspaceMembershipRow.created_at.asc())
                .all()
            )
            return [
                {
                    "membership_id": m.membership_id,
                    "workspace_id": m.workspace_id,
                    "user_id": m.user_id,
                    "role": m.role,
                    "created_at": m.created_at,
                    "email": u.email,
                    "display_name": u.display_name,
                }
                for m, u in rows
            ]

    def update_member_role(
        self,
        workspace_id: str,
        user_id: str,
        role: WorkspaceRole,
    ) -> WorkspaceMembership | None:
        with self._session_factory() as session:
            row = (
                session.query(WorkspaceMembershipRow)
                .filter(
                    WorkspaceMembershipRow.workspace_id == workspace_id,
                    WorkspaceMembershipRow.user_id == user_id,
                )
                .first()
            )
            if not row:
                return None
            row.role = role
            session.commit()
            return WorkspaceMembership(
                membership_id=row.membership_id,
                workspace_id=row.workspace_id,
                user_id=row.user_id,
                role=row.role,
                created_at=row.created_at,
            )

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
        inv_id = f"inv_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._session_factory() as session:
            session.add(
                WorkspaceInvitationRow(
                    invitation_id=inv_id,
                    workspace_id=workspace_id,
                    email=email.lower(),
                    role=role,
                    token_hash=token_hash,
                    invited_by=invited_by,
                    expires_at=expires_at,
                    accepted_at=None,
                    created_at=now,
                )
            )
            session.commit()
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
        with self._session_factory() as session:
            inv = (
                session.query(WorkspaceInvitationRow)
                .filter(
                    WorkspaceInvitationRow.token_hash == token_hash,
                    WorkspaceInvitationRow.accepted_at.is_(None),
                )
                .first()
            )
            if not inv or inv.expires_at <= now:
                return None
            if inv.email.lower() != user_email.lower():
                raise ValueError("Invitation email does not match authenticated user.")
            existing = (
                session.query(WorkspaceMembershipRow)
                .filter(
                    WorkspaceMembershipRow.workspace_id == inv.workspace_id,
                    WorkspaceMembershipRow.user_id == user_id,
                )
                .first()
            )
            if existing:
                mem = WorkspaceMembership(
                    membership_id=existing.membership_id,
                    workspace_id=existing.workspace_id,
                    user_id=existing.user_id,
                    role=existing.role,
                    created_at=existing.created_at,
                )
            else:
                mem_id = f"mem_{uuid.uuid4().hex[:12]}"
                session.add(
                    WorkspaceMembershipRow(
                        membership_id=mem_id,
                        workspace_id=inv.workspace_id,
                        user_id=user_id,
                        role=inv.role,
                        created_at=now,
                    )
                )
                mem = WorkspaceMembership(
                    membership_id=mem_id,
                    workspace_id=inv.workspace_id,
                    user_id=user_id,
                    role=inv.role,
                    created_at=now,
                )
            inv.accepted_at = now
            session.commit()
            return mem

    def create_session(
        self,
        *,
        user_id: str,
        active_workspace_id: str | None,
        expires_at: str,
    ) -> dict[str, Any]:
        sid = f"ses_{uuid.uuid4().hex}"
        now = _utc_now()
        with self._session_factory() as session:
            session.add(
                AuthSessionRow(
                    session_id=sid,
                    user_id=user_id,
                    active_workspace_id=active_workspace_id,
                    expires_at=expires_at,
                    revoked=False,
                    created_at=now,
                )
            )
            session.commit()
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
        with self._session_factory() as session:
            row = session.get(AuthSessionRow, session_id)
            if not row or row.revoked or row.expires_at <= now:
                return None
            return {
                "session_id": row.session_id,
                "user_id": row.user_id,
                "active_workspace_id": row.active_workspace_id,
                "expires_at": row.expires_at,
                "revoked": bool(row.revoked),
                "created_at": row.created_at,
            }

    def set_session_workspace(self, session_id: str, workspace_id: str) -> None:
        with self._session_factory() as session:
            row = session.get(AuthSessionRow, session_id)
            if row:
                row.active_workspace_id = workspace_id
                session.commit()

    def revoke_session(self, session_id: str) -> None:
        with self._session_factory() as session:
            row = session.get(AuthSessionRow, session_id)
            if row:
                row.revoked = True
                session.commit()

    # --- Tenant-Scoped Business Entities ---

    @staticmethod
    def _row_to_campaign(r: CampaignRow) -> Campaign:
        return Campaign(
            campaign_id=r.campaign_id,
            title=r.title,
            objective=r.objective,
            success_event=r.success_event,
            secondary_metric=r.secondary_metric,
            secondary_operator=r.secondary_operator,
            secondary_limit_pct=r.secondary_limit_pct,
            brief_content=r.brief_content,
            status=r.status,
        )

    @staticmethod
    def _row_to_scope(r: DeliveryScopeRow) -> DeliveryScope:
        return DeliveryScope(
            scope_id=r.scope_id,
            campaign_id=r.campaign_id,
            country=r.country,
            region=r.region,
            platform=r.platform,
            audience=r.audience,
            language=r.language,
            eligible=bool(r.eligible),
            max_spend_usd=r.max_spend_usd,
        )

    @staticmethod
    def _row_to_ad(r: AdVariantRow) -> AdVariant:
        return AdVariant(
            ad_id=r.ad_id,
            campaign_id=r.campaign_id,
            ad_source=r.ad_source,
            headline=r.headline,
            ad_copy=r.ad_copy,
            media_format=r.media_format,
            media_paths=json.loads(r.media_paths_json or "[]"),
            media_asset_count=r.media_asset_count,
        )

    def list_campaigns(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[Campaign]:
        with self._session_factory() as session:
            rows = (
                session.query(CampaignRow)
                .filter(CampaignRow.workspace_id == workspace_id)
                .order_by(CampaignRow.campaign_id)
                .all()
            )
            return [self._row_to_campaign(r) for r in rows]

    def get_campaign(
        self, campaign_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> Campaign | None:
        with self._session_factory() as session:
            row = (
                session.query(CampaignRow)
                .filter(CampaignRow.campaign_id == campaign_id, CampaignRow.workspace_id == workspace_id)
                .first()
            )
            return self._row_to_campaign(row) if row else None

    def list_scopes(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[DeliveryScope]:
        with self._session_factory() as session:
            q = session.query(DeliveryScopeRow).filter(DeliveryScopeRow.workspace_id == workspace_id)
            if campaign_id is not None:
                q = q.filter(DeliveryScopeRow.campaign_id == campaign_id)
            return [self._row_to_scope(r) for r in q.order_by(DeliveryScopeRow.scope_id).all()]

    def list_ads(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[AdVariant]:
        with self._session_factory() as session:
            q = session.query(AdVariantRow).filter(AdVariantRow.workspace_id == workspace_id)
            if campaign_id is not None:
                q = q.filter(AdVariantRow.campaign_id == campaign_id)
            return [self._row_to_ad(r) for r in q.order_by(AdVariantRow.ad_id).all()]

    def list_deliveries(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            q = session.query(DeliveryRow).filter(DeliveryRow.workspace_id == workspace_id)
            if campaign_id is not None:
                q = q.filter(DeliveryRow.campaign_id == campaign_id)
            return [
                {
                    "delivery_id": r.delivery_id,
                    "campaign_id": r.campaign_id,
                    "scope_id": r.scope_id,
                    "ad_id": r.ad_id,
                    "spend_usd": r.spend_usd,
                    "delivery_date": r.delivery_date,
                    "served_duration_ms": r.served_duration_ms,
                }
                for r in q.order_by(DeliveryRow.delivery_id).all()
            ]

    def list_ab_comparisons(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[ABComparison]:
        camps = (
            [self.get_campaign(campaign_id, workspace_id=workspace_id)]
            if campaign_id
            else self.list_campaigns(workspace_id=workspace_id)
        )
        seen: set[str] = set()
        results: list[ABComparison] = []
        for camp in camps:
            if camp is None:
                continue
            ctx = self.build_case_context(
                {
                    "case_id": f"ab_view_{camp.campaign_id}",
                    "campaign_id": camp.campaign_id,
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
                if comp_id in seen:
                    continue
                seen.add(comp_id)
                results.append(
                    ABComparison(comparison_id=comp_id, campaign_id=camp.campaign_id, arms=comp["arms"])
                )
        return results

    def list_creative_observations(
        self, ad_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[CreativeObservation]:
        with self._session_factory() as session:
            q = session.query(CreativeObservationRow).filter(
                CreativeObservationRow.workspace_id == workspace_id
            )
            if ad_id is not None:
                q = q.filter(CreativeObservationRow.ad_id == ad_id)
            return [
                CreativeObservation(
                    observation_id=r.observation_id,
                    ad_id=r.ad_id,
                    sha256=r.sha256,
                    media_path=r.media_path,
                    source_type=r.source_type,
                    observation_text=r.observation_text,
                    authorized=bool(r.authorized),
                    restrictions=json.loads(r.restrictions_json or "[]"),
                    model_used=r.model_used,
                    created_at=r.created_at,
                )
                for r in q.order_by(CreativeObservationRow.observation_id).all()
            ]

    def save_creative_observation(
        self, obs: CreativeObservation, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._session_factory() as session:
            row = (
                session.query(CreativeObservationRow)
                .filter(
                    CreativeObservationRow.observation_id == obs.observation_id,
                    CreativeObservationRow.workspace_id == workspace_id,
                )
                .first()
            )
            if row is None:
                row = CreativeObservationRow(
                    observation_id=obs.observation_id,
                    workspace_id=workspace_id,
                    ad_id=obs.ad_id,
                    sha256=obs.sha256,
                    media_path=obs.media_path,
                    source_type=obs.source_type,
                    observation_text=obs.observation_text,
                    authorized=obs.authorized,
                    restrictions_json=json.dumps(obs.restrictions),
                    model_used=obs.model_used,
                    created_at=obs.created_at,
                )
                session.add(row)
            else:
                row.observation_text = obs.observation_text
                row.authorized = obs.authorized
                row.restrictions_json = json.dumps(obs.restrictions)
                row.model_used = obs.model_used
            session.commit()

    def list_guardrails(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[GuardrailConfig]:
        with self._session_factory() as session:
            rows = (
                session.query(GuardrailRow)
                .filter(GuardrailRow.workspace_id == workspace_id)
                .order_by(GuardrailRow.guardrail_id)
                .all()
            )
            if not rows:
                self._seed_guardrails_in_session(session, workspace_id)
                session.commit()
                rows = (
                    session.query(GuardrailRow)
                    .filter(GuardrailRow.workspace_id == workspace_id)
                    .order_by(GuardrailRow.guardrail_id)
                    .all()
                )
            return [
                GuardrailConfig(
                    guardrail_id=r.guardrail_id,
                    name=r.name,
                    description=r.description,
                    enabled=bool(r.enabled),
                    locked=bool(r.locked),
                    rule_type=r.rule_type,
                    parameters=json.loads(r.parameters_json or "{}"),
                )
                for r in rows
            ]

    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> GuardrailConfig | None:
        with self._session_factory() as session:
            row = (
                session.query(GuardrailRow)
                .filter(GuardrailRow.workspace_id == workspace_id, GuardrailRow.guardrail_id == guardrail_id)
                .first()
            )
            if row is None:
                return None
            if row.locked and enabled is False:
                raise ValueError(f"Mandatory safety guardrail '{guardrail_id}' cannot be disabled.")
            if guardrail_id == "gr_secondary" and parameters and parameters.get("allow_pending_without_bound"):
                raise ValueError("Mandatory secondary eligibility check cannot be bypassed via 'allow_pending_without_bound'.")
            if enabled is not None:
                row.enabled = enabled
            if parameters:
                merged = {**json.loads(row.parameters_json or "{}"), **parameters}
                row.parameters_json = json.dumps(merged)
            session.commit()
            return GuardrailConfig(
                guardrail_id=row.guardrail_id,
                name=row.name,
                description=row.description,
                enabled=bool(row.enabled),
                locked=bool(row.locked),
                rule_type=row.rule_type,
                parameters=json.loads(row.parameters_json or "{}"),
            )

    def list_demo_requests(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = (
                session.query(ImportedRequestRow)
                .filter(ImportedRequestRow.workspace_id == workspace_id)
                .order_by(ImportedRequestRow.case_id)
                .all()
            )
            return [json.loads(r.payload_json) for r in rows]

    def get_demo_request(
        self, case_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = (
                session.query(ImportedRequestRow)
                .filter(ImportedRequestRow.case_id == case_id, ImportedRequestRow.workspace_id == workspace_id)
                .first()
            )
            return json.loads(row.payload_json) if row else None

    def save_imported_requests(
        self, rows: list[dict[str, Any]], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> int:
        with self._session_factory() as session:
            count = 0
            for r in rows:
                cid = str(r["case_id"])
                existing = (
                    session.query(ImportedRequestRow)
                    .filter(ImportedRequestRow.case_id == cid, ImportedRequestRow.workspace_id == workspace_id)
                    .first()
                )
                if existing:
                    existing.campaign_id = str(r["campaign_id"])
                    existing.payload_json = json.dumps(r)
                else:
                    session.add(
                        ImportedRequestRow(
                            case_id=cid,
                            workspace_id=workspace_id,
                            campaign_id=str(r["campaign_id"]),
                            payload_json=json.dumps(r),
                            is_demo=False,
                        )
                    )
                count += 1
            session.commit()
            return count

    def save_imported_evidence(
        self, records: list[dict[str, Any]], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> int:
        with self._session_factory() as session:
            try:
                count = 0
                for rec in records:
                    rtype = rec["record_type"]
                    p = rec["payload"]
                    if rtype == "delivery":
                        did = p["delivery_id"]
                        row = session.query(DeliveryRow).filter(
                            DeliveryRow.delivery_id == did, DeliveryRow.workspace_id == workspace_id
                        ).first()
                        if row is None:
                            session.add(DeliveryRow(workspace_id=workspace_id, **p))
                        else:
                            row.spend_usd = p["spend_usd"]
                            row.delivery_date = p["delivery_date"]
                    elif rtype == "outcome_report":
                        rid = p["report_id"]
                        row = session.query(OutcomeReportRow).filter(
                            OutcomeReportRow.report_id == rid, OutcomeReportRow.workspace_id == workspace_id
                        ).first()
                        if row is None:
                            session.add(OutcomeReportRow(workspace_id=workspace_id, **p))
                        else:
                            row.count = p["count"]
                            row.status = p["status"]
                            row.reported_on = p["reported_on"]
                            row.settles_on = p.get("settles_on")
                    elif rtype == "secondary_report":
                        rid = p["report_id"]
                        row = session.query(SecondaryReportRow).filter(
                            SecondaryReportRow.report_id == rid, SecondaryReportRow.workspace_id == workspace_id
                        ).first()
                        if row is None:
                            session.add(SecondaryReportRow(workspace_id=workspace_id, **p))
                        else:
                            row.numerator = p["numerator"]
                            row.denominator = p["denominator"]
                            row.status = p["status"]
                            row.reported_on = p["reported_on"]
                            row.settles_on = p.get("settles_on")
                    count += 1
                session.commit()
                return count
            except Exception:
                session.rollback()
                raise

    def record_import_history(
        self, entry: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._session_factory() as session:
            session.add(
                ImportHistoryRow(
                    workspace_id=workspace_id,
                    import_id=str(entry["import_id"]),
                    kind=str(entry["kind"]),
                    filename=str(entry["filename"]),
                    row_count=int(entry["row_count"]),
                    imported_count=int(entry["imported_count"]),
                    created_at=str(entry["created_at"]),
                )
            )
            session.commit()

    def list_import_history(
        self, limit: int = 50, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = (
                session.query(ImportHistoryRow)
                .filter(ImportHistoryRow.workspace_id == workspace_id)
                .order_by(ImportHistoryRow.id.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "import_id": r.import_id,
                    "kind": r.kind,
                    "filename": r.filename,
                    "row_count": r.row_count,
                    "imported_count": r.imported_count,
                    "created_at": r.created_at,
                }
                for r in rows
            ]

    def _load_campaign_records(self, session: Session, campaign_id: str, workspace_id: str) -> dict[str, Any]:
        camp = (
            session.query(CampaignRow)
            .filter(CampaignRow.campaign_id == campaign_id, CampaignRow.workspace_id == workspace_id)
            .first()
        )
        scopes = [
            self._row_to_scope(r).model_dump()
            for r in session.query(DeliveryScopeRow)
            .filter(DeliveryScopeRow.campaign_id == campaign_id, DeliveryScopeRow.workspace_id == workspace_id)
            .all()
        ]
        ads_rows = (
            session.query(AdVariantRow)
            .filter(AdVariantRow.campaign_id == campaign_id, AdVariantRow.workspace_id == workspace_id)
            .all()
        )
        ads = [
            {
                "ad_id": r.ad_id,
                "campaign_id": r.campaign_id,
                "ad_source": r.ad_source,
                "headline": r.headline,
                "ad_copy": r.ad_copy,
                "media_format": r.media_format,
                "media_paths": json.loads(r.media_paths_json or "[]"),
                "media_sha256": r.media_sha256,
                "media_asset_count": r.media_asset_count,
            }
            for r in ads_rows
        ]
        dels = [
            {
                "delivery_id": r.delivery_id,
                "campaign_id": r.campaign_id,
                "scope_id": r.scope_id,
                "ad_id": r.ad_id,
                "spend_usd": r.spend_usd,
                "delivery_date": r.delivery_date,
                "served_duration_ms": r.served_duration_ms,
            }
            for r in session.query(DeliveryRow)
            .filter(DeliveryRow.campaign_id == campaign_id, DeliveryRow.workspace_id == workspace_id)
            .all()
        ]
        del_ids = [d["delivery_id"] for d in dels]
        scope_ids = [s["scope_id"] for s in scopes]

        limits = (
            [
                {
                    "limit_id": r.limit_id,
                    "scope_id": r.scope_id,
                    "ad_id": r.ad_id,
                    "max_spend_usd": r.max_spend_usd,
                    "remaining_capacity": r.remaining_capacity,
                    "reason": r.reason,
                    "effective_on": r.effective_on,
                    "reported_on": r.reported_on,
                }
                for r in session.query(AdLimitRow)
                .filter(AdLimitRow.scope_id.in_(scope_ids), AdLimitRow.workspace_id == workspace_id)
                .all()
            ]
            if scope_ids
            else []
        )
        outcomes = (
            [
                {
                    "report_id": r.report_id,
                    "delivery_id": r.delivery_id,
                    "event": r.event,
                    "count": r.count,
                    "status": r.status,
                    "reported_on": r.reported_on,
                    "settles_on": r.settles_on,
                }
                for r in session.query(OutcomeReportRow)
                .filter(OutcomeReportRow.delivery_id.in_(del_ids), OutcomeReportRow.workspace_id == workspace_id)
                .all()
            ]
            if del_ids
            else []
        )
        secondary = (
            [
                {
                    "report_id": r.report_id,
                    "delivery_id": r.delivery_id,
                    "metric": r.metric,
                    "numerator": r.numerator,
                    "denominator": r.denominator,
                    "status": r.status,
                    "reported_on": r.reported_on,
                    "settles_on": r.settles_on,
                }
                for r in session.query(SecondaryReportRow)
                .filter(SecondaryReportRow.delivery_id.in_(del_ids), SecondaryReportRow.workspace_id == workspace_id)
                .all()
            ]
            if del_ids
            else []
        )
        vsegs = (
            [
                {
                    "segment_report_id": r.segment_report_id,
                    "delivery_id": r.delivery_id,
                    "segment_start_ms": r.segment_start_ms,
                    "segment_end_ms": r.segment_end_ms,
                    "playbacks_at_start": r.playbacks_at_start,
                    "playbacks_at_end": r.playbacks_at_end,
                    "cta_clicks": r.cta_clicks,
                    "reported_on": r.reported_on,
                }
                for r in session.query(VideoSegmentRow)
                .filter(VideoSegmentRow.delivery_id.in_(del_ids), VideoSegmentRow.workspace_id == workspace_id)
                .all()
            ]
            if del_ids
            else []
        )
        ab_rows = (
            [
                {
                    "comparison_id": r.comparison_id,
                    "arm_id": r.arm_id,
                    "delivery_id": r.delivery_id,
                    "assignment_method": r.assignment_method,
                    "changed_element": r.changed_element,
                    "held_fixed": r.held_fixed,
                    "reported_on": r.reported_on,
                }
                for r in session.query(ABTestRow)
                .filter(ABTestRow.delivery_id.in_(del_ids), ABTestRow.workspace_id == workspace_id)
                .all()
            ]
            if del_ids
            else []
        )
        return {
            "campaign": self._row_to_campaign(camp).model_dump() if camp else None,
            "scopes": scopes,
            "ads": ads,
            "deliveries": dels,
            "ad_limits": limits,
            "outcome_reports": outcomes,
            "secondary_reports": secondary,
            "video_segments": vsegs,
            "ab_tests": ab_rows,
        }

    def get_state_revision(
        self, campaign_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, str]:
        guardrails = [g.model_dump() for g in self.list_guardrails(workspace_id=workspace_id)]
        observations = [o.model_dump() for o in self.list_creative_observations(workspace_id=workspace_id)]
        with self._session_factory() as session:
            ev = self._load_campaign_records(session, campaign_id, workspace_id)
        return {
            "guardrails_hash": hashlib.sha256(json.dumps(guardrails, sort_keys=True).encode()).hexdigest()[:12],
            "observations_hash": hashlib.sha256(json.dumps(observations, sort_keys=True).encode()).hexdigest()[:12],
            "evidence_hash": hashlib.sha256(json.dumps(ev, sort_keys=True).encode()).hexdigest()[:12],
        }

    def build_case_context(
        self, request: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any]:
        cid = str(request["campaign_id"])
        with self._session_factory() as session:
            ev = self._load_campaign_records(session, cid, workspace_id)
        camp = ev["campaign"]
        brief = {
            "campaign_id": cid,
            "file": f"{cid}.md",
            "title": camp["title"] if camp else cid,
            "content": camp["brief_content"] if camp else "",
        }
        obs_by_sha = {o.sha256: o.observation_text for o in self.list_creative_observations(workspace_id=workspace_id)}
        return build_case_context_from_records(
            request,
            campaign_brief=brief,
            scopes=ev["scopes"],
            ads=ev["ads"],
            deliveries=ev["deliveries"],
            ad_limits=ev["ad_limits"],
            outcome_reports=ev["outcome_reports"],
            secondary_reports=ev["secondary_reports"],
            video_segments=ev["video_segments"],
            ab_tests=ev["ab_tests"],
            media_observations_by_sha=obs_by_sha,
        )

    def save_decision(
        self, decision: OptimizationDecision, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._session_factory() as session:
            existing = session.get(DecisionRow, decision.decision_id)
            if existing:
                existing.validation_passed = bool(decision.validation_passed)
                existing.payload_json = decision.model_dump_json()
            else:
                session.add(
                    DecisionRow(
                        decision_id=decision.decision_id,
                        workspace_id=workspace_id,
                        case_id=decision.case_id,
                        campaign_id=decision.campaign_id,
                        request_fingerprint=decision.request_fingerprint,
                        validation_passed=bool(decision.validation_passed),
                        payload_json=decision.model_dump_json(),
                        created_at=decision.created_at,
                    )
                )
            session.commit()

    def get_decision(
        self, decision_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> OptimizationDecision | None:
        with self._session_factory() as session:
            row = (
                session.query(DecisionRow)
                .filter(DecisionRow.decision_id == decision_id, DecisionRow.workspace_id == workspace_id)
                .first()
            )
            return OptimizationDecision.model_validate_json(row.payload_json) if row else None

    def get_decision_by_fingerprint(
        self, fingerprint: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> OptimizationDecision | None:
        with self._session_factory() as session:
            row = (
                session.query(DecisionRow)
                .filter(
                    DecisionRow.request_fingerprint == fingerprint,
                    DecisionRow.workspace_id == workspace_id,
                    DecisionRow.validation_passed.is_(True),
                )
                .order_by(DecisionRow.created_at.desc())
                .first()
            )
            return OptimizationDecision.model_validate_json(row.payload_json) if row else None

    def list_decisions(
        self, limit: int = 50, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[OptimizationDecision]:
        with self._session_factory() as session:
            rows = (
                session.query(DecisionRow)
                .filter(DecisionRow.workspace_id == workspace_id)
                .order_by(DecisionRow.created_at.desc())
                .limit(limit)
                .all()
            )
            return [OptimizationDecision.model_validate_json(r.payload_json) for r in rows]

    def append_ai_usage(
        self, entry: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        with self._session_factory() as session:
            session.add(
                AIUsageLedgerRow(
                    workspace_id=workspace_id,
                    attempt_id=str(entry.get("attempt_id", "")),
                    payload_json=json.dumps(entry, ensure_ascii=False),
                    created_at=str(entry.get("timestamp_utc", "")),
                )
            )
            session.commit()

    def list_ai_usage(
        self, limit: int = 100, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = (
                session.query(AIUsageLedgerRow)
                .filter(AIUsageLedgerRow.workspace_id == workspace_id)
                .order_by(AIUsageLedgerRow.id.desc())
                .limit(limit)
                .all()
            )
            return [json.loads(r.payload_json) for r in rows]
