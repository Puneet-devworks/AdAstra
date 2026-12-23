"""Multi-tenancy, OIDC users, workspaces, memberships, invitations, and sessions.

Revision ID: 0002_multi_tenancy_auth
Revises: 0001_initial_schema
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0002_multi_tenancy_auth"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


_TENANT_TABLES = (
    "adastra_campaigns",
    "adastra_scopes",
    "adastra_ads",
    "adastra_deliveries",
    "adastra_ad_limits",
    "adastra_outcome_reports",
    "adastra_secondary_reports",
    "adastra_video_segments",
    "adastra_ab_tests",
    "adastra_creative_observations",
    "adastra_imported_requests",
    "adastra_import_history",
    "adastra_decisions",
    "adastra_ai_usage_ledger",
)


def upgrade() -> None:
    # 1. Auth & Workspace tables
    op.create_table(
        "adastra_users",
        sa.Column("user_id", sa.String(128), primary_key=True),
        sa.Column("oidc_subject", sa.String(256), nullable=False, unique=True),
        sa.Column("email", sa.String(256), nullable=False),
        sa.Column("display_name", sa.String(256), nullable=False),
        sa.Column("avatar_url", sa.String(512), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_adastra_users_oidc_subject", "adastra_users", ["oidc_subject"])
    op.create_index("ix_adastra_users_email", "adastra_users", ["email"])

    op.create_table(
        "adastra_workspaces",
        sa.Column("workspace_id", sa.String(128), primary_key=True),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("slug", sa.String(128), nullable=False, unique=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "adastra_memberships",
        sa.Column("membership_id", sa.String(128), primary_key=True),
        sa.Column("workspace_id", sa.String(128), sa.ForeignKey("adastra_workspaces.workspace_id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(128), sa.ForeignKey("adastra_users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_membership_ws_user"),
    )
    op.create_index("ix_memberships_user_ws", "adastra_memberships", ["user_id", "workspace_id"])

    op.create_table(
        "adastra_invitations",
        sa.Column("invitation_id", sa.String(128), primary_key=True),
        sa.Column("workspace_id", sa.String(128), sa.ForeignKey("adastra_workspaces.workspace_id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(256), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("invited_by", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.String(64), nullable=False),
        sa.Column("accepted_at", sa.String(64), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_adastra_invitations_email", "adastra_invitations", ["email"])

    op.create_table(
        "adastra_sessions",
        sa.Column("session_id", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.String(128), sa.ForeignKey("adastra_users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("active_workspace_id", sa.String(128), nullable=True),
        sa.Column("expires_at", sa.String(64), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_adastra_sessions_user_id", "adastra_sessions", ["user_id"])

    # 2. Add workspace_id to existing tenant tables
    for tbl in _TENANT_TABLES:
        op.add_column(
            tbl,
            sa.Column("workspace_id", sa.String(128), nullable=False, server_default="ws_demo"),
        )
        op.create_index(f"ix_{tbl}_workspace_id", tbl, ["workspace_id"])

    op.create_index("ix_campaigns_ws_id", "adastra_campaigns", ["workspace_id", "campaign_id"])
    op.create_index("ix_decisions_ws_fp_valid", "adastra_decisions", ["workspace_id", "request_fingerprint", "validation_passed"])

    # 3. Rebuild adastra_guardrails with per-workspace composite uniqueness
    op.drop_table("adastra_guardrails")
    op.create_table(
        "adastra_guardrails",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("workspace_id", sa.String(128), nullable=False, server_default="ws_demo"),
        sa.Column("guardrail_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("locked", sa.Boolean(), nullable=False),
        sa.Column("rule_type", sa.String(64), nullable=False),
        sa.Column("parameters_json", sa.Text(), nullable=False),
        sa.UniqueConstraint("workspace_id", "guardrail_id", name="uq_guardrail_ws_id"),
    )
    op.create_index("ix_adastra_guardrails_workspace_id", "adastra_guardrails", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("adastra_guardrails")
    op.create_table(
        "adastra_guardrails",
        sa.Column("guardrail_id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("locked", sa.Boolean(), nullable=False),
        sa.Column("rule_type", sa.String(64), nullable=False),
        sa.Column("parameters_json", sa.Text(), nullable=False),
    )

    op.drop_index("ix_decisions_ws_fp_valid", table_name="adastra_decisions")
    op.drop_index("ix_campaigns_ws_id", table_name="adastra_campaigns")
    for tbl in _TENANT_TABLES:
        op.drop_index(f"ix_{tbl}_workspace_id", table_name=tbl)
        op.drop_column(tbl, "workspace_id")

    op.drop_table("adastra_sessions")
    op.drop_table("adastra_invitations")
    op.drop_table("adastra_memberships")
    op.drop_table("adastra_workspaces")
    op.drop_table("adastra_users")
