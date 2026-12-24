"""SQLAlchemy ORM models for all AdAstra PostgreSQL business and multi-tenant auth entities."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base


Base = declarative_base()


class UserRow(Base):
    __tablename__ = "adastra_users"

    user_id = Column(String(128), primary_key=True)
    oidc_subject = Column(String(256), nullable=False, unique=True, index=True)
    email = Column(String(256), nullable=False, index=True)
    display_name = Column(String(256), nullable=False, default="")
    avatar_url = Column(String(512), nullable=True)
    created_at = Column(String(64), nullable=False)


class WorkspaceRow(Base):
    __tablename__ = "adastra_workspaces"

    workspace_id = Column(String(128), primary_key=True)
    name = Column(String(256), nullable=False)
    slug = Column(String(128), nullable=False, unique=True, index=True)
    is_demo = Column(Boolean, nullable=False, default=False)
    created_by = Column(String(128), nullable=False)
    created_at = Column(String(64), nullable=False)


class WorkspaceMembershipRow(Base):
    __tablename__ = "adastra_memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_membership_ws_user"),
        Index("ix_memberships_user_ws", "user_id", "workspace_id"),
    )

    membership_id = Column(String(128), primary_key=True)
    workspace_id = Column(
        String(128),
        ForeignKey("adastra_workspaces.workspace_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        String(128),
        ForeignKey("adastra_users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = Column(String(32), nullable=False)
    created_at = Column(String(64), nullable=False)


class WorkspaceInvitationRow(Base):
    __tablename__ = "adastra_invitations"

    invitation_id = Column(String(128), primary_key=True)
    workspace_id = Column(
        String(128),
        ForeignKey("adastra_workspaces.workspace_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email = Column(String(256), nullable=False, index=True)
    role = Column(String(32), nullable=False)
    token_hash = Column(String(128), nullable=False, unique=True, index=True)
    invited_by = Column(String(128), nullable=False)
    expires_at = Column(String(64), nullable=False)
    accepted_at = Column(String(64), nullable=True)
    created_at = Column(String(64), nullable=False)


class AuthSessionRow(Base):
    __tablename__ = "adastra_sessions"

    session_id = Column(String(128), primary_key=True)
    user_id = Column(
        String(128),
        ForeignKey("adastra_users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    active_workspace_id = Column(String(128), nullable=True)
    expires_at = Column(String(64), nullable=False, index=True)
    revoked = Column(Boolean, nullable=False, default=False)
    created_at = Column(String(64), nullable=False)


class CampaignRow(Base):
    __tablename__ = "adastra_campaigns"
    __table_args__ = (Index("ix_campaigns_ws_id", "workspace_id", "campaign_id"),)

    campaign_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    title = Column(String(256), nullable=False)
    objective = Column(String(64), nullable=False)
    success_event = Column(String(128), nullable=False)
    secondary_metric = Column(String(128), nullable=False)
    secondary_operator = Column(String(8), nullable=False, default="<=")
    secondary_limit_pct = Column(Float, nullable=False)
    brief_content = Column(Text, nullable=False, default="")
    status = Column(String(32), nullable=False, default="active")


class DeliveryScopeRow(Base):
    __tablename__ = "adastra_scopes"
    __table_args__ = (Index("ix_scopes_ws_camp", "workspace_id", "campaign_id"),)

    scope_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    campaign_id = Column(
        String(128),
        ForeignKey("adastra_campaigns.campaign_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    country = Column(String(64), nullable=False, default="")
    region = Column(String(128), nullable=False, default="")
    platform = Column(String(64), nullable=False)
    audience = Column(String(256), nullable=False)
    language = Column(String(64), nullable=False, default="English")
    eligible = Column(Boolean, nullable=False, default=True)
    max_spend_usd = Column(Float, nullable=True)


class AdVariantRow(Base):
    __tablename__ = "adastra_ads"
    __table_args__ = (Index("ix_ads_ws_camp", "workspace_id", "campaign_id"),)

    ad_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    campaign_id = Column(
        String(128),
        ForeignKey("adastra_campaigns.campaign_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ad_source = Column(String(64), nullable=False, default="primary")
    headline = Column(String(512), nullable=False, default="")
    ad_copy = Column(Text, nullable=False, default="")
    media_format = Column(String(32), nullable=False, default="text_only")
    media_paths_json = Column(Text, nullable=False, default="[]")
    media_sha256 = Column(String(64), nullable=True)
    media_asset_count = Column(Integer, nullable=False, default=0)


class DeliveryRow(Base):
    __tablename__ = "adastra_deliveries"
    __table_args__ = (
        CheckConstraint("spend_usd >= 0", name="ck_deliveries_spend_nonneg"),
        Index("ix_deliveries_camp_date", "campaign_id", "delivery_date"),
        Index("ix_deliveries_ws_camp", "workspace_id", "campaign_id"),
    )

    delivery_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    campaign_id = Column(
        String(128),
        ForeignKey("adastra_campaigns.campaign_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scope_id = Column(
        String(128),
        ForeignKey("adastra_scopes.scope_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ad_id = Column(
        String(128),
        ForeignKey("adastra_ads.ad_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    spend_usd = Column(Float, nullable=False)
    delivery_date = Column(String(16), nullable=False, index=True)
    served_duration_ms = Column(Integer, nullable=True)


class AdLimitRow(Base):
    __tablename__ = "adastra_ad_limits"
    __table_args__ = (Index("ix_ad_limits_pair", "scope_id", "ad_id"),)

    limit_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    scope_id = Column(
        String(128),
        ForeignKey("adastra_scopes.scope_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ad_id = Column(
        String(128),
        ForeignKey("adastra_ads.ad_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    max_spend_usd = Column(Float, nullable=True)
    remaining_capacity = Column(Float, nullable=True)
    reason = Column(Text, nullable=False, default="")
    effective_on = Column(String(16), nullable=False)
    reported_on = Column(String(16), nullable=False)


class OutcomeReportRow(Base):
    __tablename__ = "adastra_outcome_reports"
    __table_args__ = (Index("ix_outcome_del_event", "delivery_id", "event"),)

    report_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    delivery_id = Column(
        String(128),
        ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event = Column(String(128), nullable=False)
    count = Column(Integer, nullable=True)
    status = Column(String(32), nullable=False, default="confirmed")
    reported_on = Column(String(16), nullable=False)
    settles_on = Column(String(16), nullable=True)


class SecondaryReportRow(Base):
    __tablename__ = "adastra_secondary_reports"
    __table_args__ = (Index("ix_secondary_del_metric", "delivery_id", "metric"),)

    report_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    delivery_id = Column(
        String(128),
        ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    metric = Column(String(128), nullable=False)
    numerator = Column(Integer, nullable=True)
    denominator = Column(Integer, nullable=True)
    status = Column(String(32), nullable=False, default="confirmed")
    reported_on = Column(String(16), nullable=False)
    settles_on = Column(String(16), nullable=True)


class VideoSegmentRow(Base):
    __tablename__ = "adastra_video_segments"

    segment_report_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    delivery_id = Column(
        String(128),
        ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    segment_start_ms = Column(Integer, nullable=False)
    segment_end_ms = Column(Integer, nullable=False)
    playbacks_at_start = Column(Integer, nullable=False)
    playbacks_at_end = Column(Integer, nullable=False)
    cta_clicks = Column(Integer, nullable=False)
    reported_on = Column(String(16), nullable=False)


class ABTestRow(Base):
    __tablename__ = "adastra_ab_tests"
    __table_args__ = (
        UniqueConstraint("comparison_id", "arm_id", "delivery_id", name="uq_ab_comp_arm_del"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    comparison_id = Column(String(128), nullable=False, index=True)
    arm_id = Column(String(128), nullable=False)
    delivery_id = Column(
        String(128),
        ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assignment_method = Column(String(128), nullable=False)
    changed_element = Column(String(256), nullable=False)
    held_fixed = Column(String(256), nullable=False)
    reported_on = Column(String(16), nullable=False)


class CreativeObservationRow(Base):
    __tablename__ = "adastra_creative_observations"
    __table_args__ = (Index("ix_obs_ws_ad", "workspace_id", "ad_id"),)

    observation_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    ad_id = Column(String(128), nullable=False, index=True)
    sha256 = Column(String(64), nullable=False, index=True)
    media_path = Column(String(512), nullable=False)
    source_type = Column(String(64), nullable=False, default="fixture_observation")
    observation_text = Column(Text, nullable=False)
    authorized = Column(Boolean, nullable=False, default=True)
    restrictions_json = Column(Text, nullable=False, default="[]")
    model_used = Column(String(128), nullable=True)
    created_at = Column(String(64), nullable=False)


class GuardrailRow(Base):
    __tablename__ = "adastra_guardrails"
    __table_args__ = (
        UniqueConstraint("workspace_id", "guardrail_id", name="uq_guardrail_ws_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    guardrail_id = Column(String(64), nullable=False, index=True)
    name = Column(String(256), nullable=False)
    description = Column(Text, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    locked = Column(Boolean, nullable=False, default=False)
    rule_type = Column(String(64), nullable=False)
    parameters_json = Column(Text, nullable=False, default="{}")


class ImportedRequestRow(Base):
    __tablename__ = "adastra_imported_requests"
    __table_args__ = (Index("ix_impreq_ws_camp", "workspace_id", "campaign_id"),)

    case_id = Column(String(128), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    campaign_id = Column(String(128), nullable=False, index=True)
    payload_json = Column(Text, nullable=False)
    is_demo = Column(Boolean, nullable=False, default=False)


class ImportHistoryRow(Base):
    __tablename__ = "adastra_import_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    import_id = Column(String(64), nullable=False, unique=True)
    kind = Column(String(32), nullable=False)
    filename = Column(String(256), nullable=False)
    row_count = Column(Integer, nullable=False)
    imported_count = Column(Integer, nullable=False)
    created_at = Column(String(64), nullable=False)


class DecisionRow(Base):
    __tablename__ = "adastra_decisions"
    __table_args__ = (
        Index("ix_decisions_ws_fp_valid", "workspace_id", "request_fingerprint", "validation_passed"),
    )

    decision_id = Column(String(64), primary_key=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    case_id = Column(String(128), nullable=False, index=True)
    campaign_id = Column(String(128), nullable=False, index=True)
    request_fingerprint = Column(String(64), nullable=False, index=True)
    validation_passed = Column(Boolean, nullable=False, default=True)
    payload_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)


class AIUsageLedgerRow(Base):
    __tablename__ = "adastra_ai_usage_ledger"

    id = Column(Integer, primary_key=True, autoincrement=True)
    workspace_id = Column(String(128), nullable=False, default="ws_demo", index=True)
    attempt_id = Column(String(64), nullable=False, index=True)
    payload_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)


class AIWorkspaceQuotaRow(Base):
    __tablename__ = "adastra_ai_quotas"

    workspace_id = Column(String(128), primary_key=True)
    max_api_calls = Column(Integer, nullable=False, default=25)
    max_total_tokens = Column(Integer, nullable=False, default=120000)
    max_cost_usd = Column(Float, nullable=False, default=0.50)
    max_concurrent_requests = Column(Integer, nullable=False, default=4)
    rate_limit_per_minute = Column(Integer, nullable=False, default=30)
    allow_unpriced_models = Column(Boolean, nullable=False, default=False)
    updated_at = Column(String(64), nullable=False)


class AIReservationRow(Base):
    __tablename__ = "adastra_ai_reservations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "request_id", name="uq_ai_res_ws_req"),
        Index("ix_ai_res_ws_status", "workspace_id", "status"),
    )

    reservation_id = Column(String(64), primary_key=True)
    workspace_id = Column(String(128), nullable=False, index=True)
    request_id = Column(String(128), nullable=False)
    provider = Column(String(64), nullable=False)
    model = Column(String(128), nullable=False)
    est_tokens = Column(Integer, nullable=False)
    est_cost_usd = Column(Float, nullable=False)
    actual_tokens = Column(Integer, nullable=True)
    actual_cost_usd = Column(Float, nullable=True)
    status = Column(String(32), nullable=False, default="reserved")
    created_at = Column(String(64), nullable=False, index=True)
    settled_at = Column(String(64), nullable=True)


class AIProviderHealthRow(Base):
    __tablename__ = "adastra_ai_provider_health"

    provider_id = Column(String(64), primary_key=True)
    state = Column(String(32), nullable=False, default="closed")
    failure_count = Column(Integer, nullable=False, default=0)
    probe_in_flight = Column(Boolean, nullable=False, default=False)
    last_failure_at = Column(String(64), nullable=True)
    opened_until = Column(String(64), nullable=True)
    updated_at = Column(String(64), nullable=False)


class InflightRequestRow(Base):
    __tablename__ = "adastra_inflight_requests"

    workspace_id = Column(String(128), primary_key=True)
    request_fingerprint = Column(String(64), primary_key=True)
    owner_id = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="running")
    decision_id = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    fence_token = Column(Integer, nullable=False, default=1)
    expires_at = Column(String(64), nullable=False)
    updated_at = Column(String(64), nullable=False)
