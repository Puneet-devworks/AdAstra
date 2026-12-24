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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.adapters.base import StorageAdapter
from backend.adapters.context_builder import build_case_context_from_records
from backend.adapters.local import MANDATORY_LOCKED_GUARDRAILS
from backend.adapters.pg_models import (
    ABTestRow,
    AIProviderHealthRow,
    AIReservationRow,
    AIUsageLedgerRow,
    AIWorkspaceQuotaRow,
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
    InflightRequestRow,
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
        with self._session_factory() as session:
            lock_row = (
                session.query(InflightRequestRow)
                .filter(
                    InflightRequestRow.workspace_id == workspace_id,
                    InflightRequestRow.request_fingerprint == fingerprint,
                )
                .with_for_update()
                .first()
            )
            if (
                lock_row is None
                or lock_row.owner_id != owner_id
                or int(lock_row.fence_token or 0) != fence_token
                or lock_row.status != "running"
            ):
                session.commit()
                return False
            d_row = DecisionRow(
                decision_id=decision.decision_id,
                workspace_id=workspace_id,
                case_id=decision.case_id,
                campaign_id=decision.campaign_id,
                request_fingerprint=decision.request_fingerprint,
                validation_passed=bool(decision.validation_passed),
                payload_json=decision.model_dump_json(),
                created_at=decision.created_at,
            )
            session.merge(d_row)
            lock_row.status = "completed"
            lock_row.decision_id = decision.decision_id
            lock_row.error_message = None
            lock_row.updated_at = now_iso
            session.commit()
            return True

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

    # --- Durable AI Governance, Quotas, Reservations & Provider Health ---

    def _get_or_init_quota_pg(
        self,
        session: Session,
        workspace_id: str,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
        for_update: bool = False,
    ) -> AIWorkspaceQuotaRow:
        q = session.query(AIWorkspaceQuotaRow).filter(AIWorkspaceQuotaRow.workspace_id == workspace_id)
        if for_update:
            q = q.with_for_update()
        row = q.first()
        if row is None:
            if session.bind and session.bind.dialect.name == "postgresql":
                from sqlalchemy.dialects.postgresql import insert as pg_insert

                stmt = (
                    pg_insert(AIWorkspaceQuotaRow)
                    .values(
                        workspace_id=workspace_id,
                        max_api_calls=default_calls,
                        max_total_tokens=default_tokens,
                        max_cost_usd=default_cost_usd,
                        max_concurrent_requests=4,
                        rate_limit_per_minute=30,
                        allow_unpriced_models=False,
                        updated_at=_utc_now(),
                    )
                    .on_conflict_do_nothing(index_elements=["workspace_id"])
                )
                session.execute(stmt)
                session.flush()
            else:
                try:
                    with session.begin_nested():
                        session.add(
                            AIWorkspaceQuotaRow(
                                workspace_id=workspace_id,
                                max_api_calls=default_calls,
                                max_total_tokens=default_tokens,
                                max_cost_usd=default_cost_usd,
                                max_concurrent_requests=4,
                                rate_limit_per_minute=30,
                                allow_unpriced_models=False,
                                updated_at=_utc_now(),
                            )
                        )
                        session.flush()
                except IntegrityError:
                    pass
            row = q.first()
            assert row is not None
        return row

    @staticmethod
    def _quota_to_dict(r: AIWorkspaceQuotaRow) -> dict[str, Any]:
        return {
            "workspace_id": r.workspace_id,
            "max_api_calls": r.max_api_calls,
            "max_total_tokens": r.max_total_tokens,
            "max_cost_usd": r.max_cost_usd,
            "max_concurrent_requests": r.max_concurrent_requests,
            "rate_limit_per_minute": r.rate_limit_per_minute,
            "allow_unpriced_models": bool(r.allow_unpriced_models),
            "updated_at": r.updated_at,
        }

    def get_ai_quota(
        self,
        workspace_id: str = DEMO_WORKSPACE_ID,
        *,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            row = self._get_or_init_quota_pg(session, workspace_id, default_calls, default_tokens, default_cost_usd)
            session.commit()
            return self._quota_to_dict(row)

    def update_ai_quota(
        self,
        workspace_id: str,
        updates: dict[str, Any],
        *,
        global_max_calls: int = 25,
        global_max_tokens: int = 120000,
        global_max_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            row = self._get_or_init_quota_pg(
                session, workspace_id, global_max_calls, global_max_tokens, global_max_cost_usd, for_update=True
            )
            if updates.get("max_api_calls") is not None:
                if int(updates["max_api_calls"]) > global_max_calls:
                    raise ValueError(f"max_api_calls cannot exceed global cap ({global_max_calls}).")
                row.max_api_calls = int(updates["max_api_calls"])
            if updates.get("max_total_tokens") is not None:
                if int(updates["max_total_tokens"]) > global_max_tokens:
                    raise ValueError(f"max_total_tokens cannot exceed global cap ({global_max_tokens}).")
                row.max_total_tokens = int(updates["max_total_tokens"])
            if updates.get("max_cost_usd") is not None:
                if float(updates["max_cost_usd"]) > global_max_cost_usd + 1e-9:
                    raise ValueError(f"max_cost_usd cannot exceed global cap (${global_max_cost_usd:.4f}).")
                row.max_cost_usd = float(updates["max_cost_usd"])
            if updates.get("max_concurrent_requests") is not None:
                row.max_concurrent_requests = int(updates["max_concurrent_requests"])
            if updates.get("rate_limit_per_minute") is not None:
                row.rate_limit_per_minute = int(updates["rate_limit_per_minute"])
            if updates.get("allow_unpriced_models") is not None:
                row.allow_unpriced_models = bool(updates["allow_unpriced_models"])
            row.updated_at = _utc_now()
            session.commit()
            return self._quota_to_dict(row)

    @staticmethod
    def _res_to_dict(r: AIReservationRow) -> dict[str, Any]:
        return {
            "reservation_id": r.reservation_id,
            "workspace_id": r.workspace_id,
            "request_id": r.request_id,
            "provider": r.provider,
            "model": r.model,
            "est_tokens": r.est_tokens,
            "est_cost_usd": r.est_cost_usd,
            "actual_tokens": r.actual_tokens,
            "actual_cost_usd": r.actual_cost_usd,
            "status": r.status,
            "created_at": r.created_at,
            "settled_at": r.settled_at,
        }

    def _compute_usage_pg(self, session: Session, workspace_id: str, q_dict: dict[str, Any]) -> dict[str, Any]:
        rows = (
            session.query(AIReservationRow)
            .filter(AIReservationRow.workspace_id == workspace_id)
            .order_by(AIReservationRow.created_at.desc())
            .all()
        )
        used_calls = used_tokens = res_calls = res_tokens = recent_minute_calls = 0
        used_cost = res_cost = unknown_liab = 0.0
        one_min_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat()
        recent: list[dict[str, Any]] = []

        for idx, r in enumerate(rows):
            if idx < 20:
                recent.append(self._res_to_dict(r))
            if r.created_at >= one_min_ago and r.status != "released":
                recent_minute_calls += 1
            if r.status == "reserved":
                res_calls += 1
                res_tokens += int(r.est_tokens)
                res_cost += float(r.est_cost_usd)
            elif r.status in ("settled", "failed_unknown", "unknown_liability"):
                used_calls += 1
                used_tokens += int(r.actual_tokens if r.actual_tokens is not None else r.est_tokens)
                if r.actual_cost_usd is not None:
                    used_cost += float(r.actual_cost_usd)
                else:
                    unknown_liab += float(r.est_cost_usd)

        eff_calls = used_calls + res_calls
        eff_tokens = used_tokens + res_tokens
        eff_cost = used_cost + res_cost + unknown_liab
        return {
            "workspace_id": workspace_id,
            "quotas": q_dict,
            "used_calls": used_calls,
            "used_tokens": used_tokens,
            "used_cost_usd": round(used_cost, 6),
            "reserved_calls": res_calls,
            "reserved_tokens": res_tokens,
            "reserved_cost_usd": round(res_cost, 6),
            "unknown_cost_liability_usd": round(unknown_liab, 6),
            "remaining_calls": max(0, q_dict["max_api_calls"] - eff_calls),
            "remaining_tokens": max(0, q_dict["max_total_tokens"] - eff_tokens),
            "remaining_cost_usd": round(max(0.0, q_dict["max_cost_usd"] - eff_cost), 6),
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
        from backend.engine.governor import BudgetLimitReached

        with self._session_factory() as session:
            # Transaction-scoped advisory lock serializes global concurrency/rate checks across workspaces
            if session.bind and session.bind.dialect.name == "postgresql":
                session.execute(text("SELECT pg_advisory_xact_lock(9421001)"))

            # Row-level lock on workspace quota row serializes concurrent reservations across replicas
            q_row = self._get_or_init_quota_pg(
                session, workspace_id, global_max_calls, global_max_tokens, global_max_cost_usd, for_update=True
            )
            existing = (
                session.query(AIReservationRow)
                .filter(AIReservationRow.workspace_id == workspace_id, AIReservationRow.request_id == request_id)
                .first()
            )
            if existing:
                session.commit()
                return self._res_to_dict(existing)

            global_reserved = (
                session.query(AIReservationRow)
                .filter(AIReservationRow.status == "reserved")
                .count()
            )
            if global_reserved >= global_max_concurrent:
                raise BudgetLimitReached("Global max_concurrent_ai_requests reached.")

            minute_cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=60)).isoformat()
            global_recent = (
                session.query(AIReservationRow)
                .filter(AIReservationRow.created_at >= minute_cutoff)
                .count()
            )
            if global_recent >= global_rate_limit_per_minute:
                raise BudgetLimitReached("Global rate_limit_per_minute exceeded.")

            q_dict = self._quota_to_dict(q_row)
            summary = self._compute_usage_pg(session, workspace_id, q_dict)

            if summary["reserved_calls"] >= q_dict["max_concurrent_requests"]:
                raise BudgetLimitReached("Workspace max_concurrent_requests reached.")
            if summary["recent_minute_calls"] >= q_dict["rate_limit_per_minute"]:
                raise BudgetLimitReached("Workspace rate_limit_per_minute exceeded.")

            eff_calls = summary["used_calls"] + summary["reserved_calls"] + 1
            eff_tokens = summary["used_tokens"] + summary["reserved_tokens"] + est_tokens
            eff_cost = summary["used_cost_usd"] + summary["reserved_cost_usd"] + summary["unknown_cost_liability_usd"] + est_cost_usd

            if eff_calls > min(q_dict["max_api_calls"], global_max_calls):
                raise BudgetLimitReached("Workspace/global max_api_calls budget reached.")
            if eff_tokens > min(q_dict["max_total_tokens"], global_max_tokens):
                raise BudgetLimitReached("Workspace/global max_total_tokens budget reached.")
            if eff_cost > min(q_dict["max_cost_usd"], global_max_cost_usd) + 1e-9:
                raise BudgetLimitReached("Workspace/global max_cost_usd budget reached.")

            rid = f"res_{uuid.uuid4().hex[:14]}"
            now = _utc_now()
            row = AIReservationRow(
                reservation_id=rid,
                workspace_id=workspace_id,
                request_id=request_id,
                provider=provider,
                model=model,
                est_tokens=est_tokens,
                est_cost_usd=est_cost_usd,
                actual_tokens=None,
                actual_cost_usd=None,
                status="reserved",
                created_at=now,
                settled_at=None,
            )
            session.add(row)
            session.commit()
            return self._res_to_dict(row)

    def settle_ai_reservation(
        self,
        *,
        reservation_id: str,
        actual_tokens: int | None,
        actual_cost_usd: float | None,
        status: str = "settled",
    ) -> dict[str, Any] | None:
        with self._session_factory() as session:
            row = (
                session.query(AIReservationRow)
                .filter(AIReservationRow.reservation_id == reservation_id)
                .with_for_update()
                .first()
            )
            if not row:
                return None
            if row.status != "reserved":
                session.commit()
                return self._res_to_dict(row)
            row.actual_tokens = actual_tokens
            row.actual_cost_usd = actual_cost_usd
            row.status = status
            row.settled_at = _utc_now()
            session.commit()
            return self._res_to_dict(row)

    def reconcile_stale_reservations(self, max_age_seconds: int = 300) -> int:
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=max_age_seconds)).isoformat()
        now = _utc_now()
        with self._session_factory() as session:
            rows = (
                session.query(AIReservationRow)
                .filter(AIReservationRow.status == "reserved", AIReservationRow.created_at < cutoff)
                .with_for_update(skip_locked=True)
                .all()
            )
            for row in rows:
                row.status = "unknown_liability"
                row.settled_at = now
            session.commit()
            return len(rows)

    def get_ai_usage_summary(
        self,
        workspace_id: str = DEMO_WORKSPACE_ID,
        *,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            q_row = self._get_or_init_quota_pg(session, workspace_id, default_calls, default_tokens, default_cost_usd)
            session.commit()
            return self._compute_usage_pg(session, workspace_id, self._quota_to_dict(q_row))

    def list_provider_health(self) -> dict[str, dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.query(AIProviderHealthRow).all()
            return {
                r.provider_id: {
                    "provider_id": r.provider_id,
                    "state": r.state,
                    "failure_count": r.failure_count,
                    "last_failure_at": r.last_failure_at,
                    "opened_until": r.opened_until,
                    "probe_in_flight": bool(r.probe_in_flight),
                    "updated_at": r.updated_at,
                }
                for r in rows
            }

    def save_provider_health(self, provider_id: str, state: dict[str, Any]) -> None:
        with self._session_factory() as session:
            row = session.get(AIProviderHealthRow, provider_id)
            now = str(state.get("updated_at") or _utc_now())
            if row is None:
                row = AIProviderHealthRow(
                    provider_id=provider_id,
                    state=str(state.get("state", "closed")),
                    failure_count=int(state.get("failure_count", 0)),
                    last_failure_at=state.get("last_failure_at"),
                    opened_until=state.get("opened_until"),
                    probe_in_flight=bool(state.get("probe_in_flight", False)),
                    updated_at=now,
                )
                session.add(row)
            else:
                row.state = str(state.get("state", "closed"))
                row.failure_count = int(state.get("failure_count", 0))
                row.last_failure_at = state.get("last_failure_at")
                row.opened_until = state.get("opened_until")
                row.probe_in_flight = bool(state.get("probe_in_flight", False))
                row.updated_at = now
            session.commit()

    def try_acquire_circuit_probe(
        self, provider_id: str, cooldown_seconds: float = 30.0
    ) -> tuple[bool, str]:
        now_dt = dt.datetime.now(dt.timezone.utc)
        now_iso = now_dt.isoformat()
        with self._session_factory() as session:
            row = (
                session.query(AIProviderHealthRow)
                .filter(AIProviderHealthRow.provider_id == provider_id)
                .with_for_update()
                .first()
            )
            if row is None:
                try:
                    row = AIProviderHealthRow(
                        provider_id=provider_id,
                        state="closed",
                        failure_count=0,
                        last_failure_at=None,
                        opened_until=None,
                        probe_in_flight=False,
                        updated_at=now_iso,
                    )
                    session.add(row)
                    session.commit()
                    return True, "closed"
                except IntegrityError:
                    session.rollback()
                    row = (
                        session.query(AIProviderHealthRow)
                        .filter(AIProviderHealthRow.provider_id == provider_id)
                        .with_for_update()
                        .first()
                    )
                    if row is None:
                        return False, "open"

            if row.state == "closed":
                session.commit()
                return True, "closed"

            if row.state == "open":
                if row.opened_until:
                    try:
                        if now_dt < dt.datetime.fromisoformat(row.opened_until):
                            session.commit()
                            return False, "open"
                    except ValueError:
                        pass
                row.state = "half_open"
                row.probe_in_flight = True
                row.updated_at = now_iso
                session.commit()
                return True, "half_open"

            # half_open
            if not row.probe_in_flight:
                row.probe_in_flight = True
                row.updated_at = now_iso
                session.commit()
                return True, "half_open"
            session.commit()
            return False, "half_open"

    def record_circuit_outcome(
        self,
        provider_id: str,
        *,
        success: bool,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ) -> dict[str, Any]:
        now_dt = dt.datetime.now(dt.timezone.utc)
        now_iso = now_dt.isoformat()
        with self._session_factory() as session:
            row = (
                session.query(AIProviderHealthRow)
                .filter(AIProviderHealthRow.provider_id == provider_id)
                .with_for_update()
                .first()
            )
            if row is None:
                row = AIProviderHealthRow(
                    provider_id=provider_id,
                    state="closed",
                    failure_count=0,
                    last_failure_at=None,
                    opened_until=None,
                    probe_in_flight=False,
                    updated_at=now_iso,
                )
                session.add(row)

            if success:
                row.state = "closed"
                row.failure_count = 0
                row.last_failure_at = None
                row.opened_until = None
                row.probe_in_flight = False
                row.updated_at = now_iso
            else:
                fails = int(row.failure_count or 0) + 1
                opened = fails >= failure_threshold
                row.state = "open" if opened else "closed"
                row.failure_count = fails
                row.last_failure_at = now_iso
                row.opened_until = (now_dt + dt.timedelta(seconds=cooldown_seconds)).isoformat() if opened else None
                row.probe_in_flight = False
                row.updated_at = now_iso

            session.commit()
            return {
                "provider_id": row.provider_id,
                "state": row.state,
                "failure_count": row.failure_count,
                "last_failure_at": row.last_failure_at,
                "opened_until": row.opened_until,
                "probe_in_flight": bool(row.probe_in_flight),
                "updated_at": row.updated_at,
            }

    def acquire_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        ttl_seconds: int = 60,
    ) -> dict[str, Any]:
        now_dt = dt.datetime.now(dt.timezone.utc)
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + dt.timedelta(seconds=ttl_seconds)).isoformat()
        for attempt in range(2):
            with self._session_factory() as session:
                row = (
                    session.query(InflightRequestRow)
                    .filter(
                        InflightRequestRow.workspace_id == workspace_id,
                        InflightRequestRow.request_fingerprint == fingerprint,
                    )
                    .with_for_update()
                    .first()
                )
                if row is not None:
                    expired = False
                    try:
                        expired = now_dt >= dt.datetime.fromisoformat(row.expires_at)
                    except ValueError:
                        expired = True
                    if row.status == "running" and not expired and row.owner_id != owner_id:
                        out = {
                            "acquired": False,
                            "role": "follower",
                            "workspace_id": row.workspace_id,
                            "request_fingerprint": row.request_fingerprint,
                            "owner_id": row.owner_id,
                            "status": row.status,
                            "decision_id": row.decision_id,
                            "error_message": row.error_message,
                            "expires_at": row.expires_at,
                        }
                        session.commit()
                        return out
                    row.owner_id = owner_id
                    row.status = "running"
                    row.decision_id = None
                    row.error_message = None
                    row.fence_token = int(row.fence_token or 0) + 1
                    row.expires_at = exp_iso
                    row.updated_at = now_iso
                    new_fence = int(row.fence_token)
                    session.commit()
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
                    new_row = InflightRequestRow(
                        workspace_id=workspace_id,
                        request_fingerprint=fingerprint,
                        owner_id=owner_id,
                        status="running",
                        decision_id=None,
                        error_message=None,
                        fence_token=1,
                        expires_at=exp_iso,
                        updated_at=now_iso,
                    )
                    session.add(new_row)
                    session.commit()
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
                except IntegrityError:
                    session.rollback()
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
        now_dt = dt.datetime.now(dt.timezone.utc)
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + dt.timedelta(seconds=ttl_seconds)).isoformat()
        with self._session_factory() as session:
            row = (
                session.query(InflightRequestRow)
                .filter(
                    InflightRequestRow.workspace_id == workspace_id,
                    InflightRequestRow.request_fingerprint == fingerprint,
                    InflightRequestRow.owner_id == owner_id,
                    InflightRequestRow.fence_token == fence_token,
                    InflightRequestRow.status == "running",
                )
                .with_for_update()
                .first()
            )
            if row is None:
                session.commit()
                return False
            row.expires_at = exp_iso
            row.updated_at = now_iso
            session.commit()
            return True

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
        with self._session_factory() as session:
            q = session.query(InflightRequestRow).filter(
                InflightRequestRow.workspace_id == workspace_id,
                InflightRequestRow.request_fingerprint == fingerprint,
                InflightRequestRow.owner_id == owner_id,
            )
            if fence_token is not None:
                q = q.filter(InflightRequestRow.fence_token == fence_token)
            row = q.with_for_update().first()
            if row is not None:
                row.status = status
                row.decision_id = decision_id
                row.error_message = error_message
                row.updated_at = now_iso
                session.commit()
                return True
            session.commit()
            return False
