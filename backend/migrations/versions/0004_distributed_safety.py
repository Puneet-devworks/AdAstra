"""Distributed single-flight inflight table and atomic circuit-breaker probe flag.

Revision ID: 0004_distributed_safety
Revises: 0003_ai_gateway_governance
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0004_distributed_safety"
down_revision = "0003_ai_gateway_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "adastra_ai_provider_health",
        sa.Column("probe_in_flight", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "adastra_inflight_requests",
        sa.Column("workspace_id", sa.String(128), primary_key=True),
        sa.Column("request_fingerprint", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("decision_id", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("adastra_inflight_requests")
    op.drop_column("adastra_ai_provider_health", "probe_in_flight")
