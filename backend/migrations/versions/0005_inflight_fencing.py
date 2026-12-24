"""Add fencing token column to adastra_inflight_requests for safe renewable leases.

Revision ID: 0005_inflight_fencing
Revises: 0004_distributed_safety
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0005_inflight_fencing"
down_revision = "0004_distributed_safety"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "adastra_inflight_requests",
        sa.Column("fence_token", sa.BigInteger(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("adastra_inflight_requests", "fence_token")
