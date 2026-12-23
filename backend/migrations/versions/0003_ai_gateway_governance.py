"""Durable AI gateway quotas, atomic reservations, and provider circuit-breaker state.

Revision ID: 0003_ai_gateway_governance
Revises: 0002_multi_tenancy_auth
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0003_ai_gateway_governance"
down_revision = "0002_multi_tenancy_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "adastra_ai_quotas",
        sa.Column("workspace_id", sa.String(128), primary_key=True),
        sa.Column("max_api_calls", sa.Integer(), nullable=False, server_default="25"),
        sa.Column("max_total_tokens", sa.Integer(), nullable=False, server_default="120000"),
        sa.Column("max_cost_usd", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("max_concurrent_requests", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("allow_unpriced_models", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "adastra_ai_reservations",
        sa.Column("reservation_id", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("est_tokens", sa.Integer(), nullable=False),
        sa.Column("est_cost_usd", sa.Float(), nullable=False),
        sa.Column("actual_tokens", sa.Integer(), nullable=True),
        sa.Column("actual_cost_usd", sa.Float(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("settled_at", sa.String(64), nullable=True),
        sa.UniqueConstraint("workspace_id", "request_id", name="uq_ai_res_ws_req"),
    )
    op.create_index("ix_adastra_ai_reservations_workspace_id", "adastra_ai_reservations", ["workspace_id"])
    op.create_index("ix_ai_res_ws_status", "adastra_ai_reservations", ["workspace_id", "status"])
    op.create_index("ix_adastra_ai_reservations_created_at", "adastra_ai_reservations", ["created_at"])

    op.create_table(
        "adastra_ai_provider_health",
        sa.Column("provider_id", sa.String(64), primary_key=True),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_failure_at", sa.String(64), nullable=True),
        sa.Column("opened_until", sa.String(64), nullable=True),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("adastra_ai_provider_health")
    op.drop_table("adastra_ai_reservations")
    op.drop_table("adastra_ai_quotas")
