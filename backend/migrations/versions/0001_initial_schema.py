"""Initial AdAstra PostgreSQL schema for all business entities.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "adastra_campaigns",
        sa.Column("campaign_id", sa.String(128), primary_key=True),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("objective", sa.String(64), nullable=False),
        sa.Column("success_event", sa.String(128), nullable=False),
        sa.Column("secondary_metric", sa.String(128), nullable=False),
        sa.Column("secondary_operator", sa.String(8), nullable=False),
        sa.Column("secondary_limit_pct", sa.Float(), nullable=False),
        sa.Column("brief_content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
    )

    op.create_table(
        "adastra_scopes",
        sa.Column("scope_id", sa.String(128), primary_key=True),
        sa.Column("campaign_id", sa.String(128), sa.ForeignKey("adastra_campaigns.campaign_id", ondelete="CASCADE"), nullable=False),
        sa.Column("country", sa.String(64), nullable=False),
        sa.Column("region", sa.String(128), nullable=False),
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column("audience", sa.String(256), nullable=False),
        sa.Column("language", sa.String(64), nullable=False),
        sa.Column("eligible", sa.Boolean(), nullable=False),
        sa.Column("max_spend_usd", sa.Float(), nullable=True),
    )
    op.create_index("ix_adastra_scopes_campaign_id", "adastra_scopes", ["campaign_id"])

    op.create_table(
        "adastra_ads",
        sa.Column("ad_id", sa.String(128), primary_key=True),
        sa.Column("campaign_id", sa.String(128), sa.ForeignKey("adastra_campaigns.campaign_id", ondelete="CASCADE"), nullable=False),
        sa.Column("ad_source", sa.String(64), nullable=False),
        sa.Column("headline", sa.String(512), nullable=False),
        sa.Column("ad_copy", sa.Text(), nullable=False),
        sa.Column("media_format", sa.String(32), nullable=False),
        sa.Column("media_paths_json", sa.Text(), nullable=False),
        sa.Column("media_sha256", sa.String(64), nullable=True),
        sa.Column("media_asset_count", sa.Integer(), nullable=False),
    )
    op.create_index("ix_adastra_ads_campaign_id", "adastra_ads", ["campaign_id"])

    op.create_table(
        "adastra_deliveries",
        sa.Column("delivery_id", sa.String(128), primary_key=True),
        sa.Column("campaign_id", sa.String(128), sa.ForeignKey("adastra_campaigns.campaign_id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope_id", sa.String(128), sa.ForeignKey("adastra_scopes.scope_id", ondelete="CASCADE"), nullable=False),
        sa.Column("ad_id", sa.String(128), sa.ForeignKey("adastra_ads.ad_id", ondelete="CASCADE"), nullable=False),
        sa.Column("spend_usd", sa.Float(), nullable=False),
        sa.Column("delivery_date", sa.String(16), nullable=False),
        sa.Column("served_duration_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint("spend_usd >= 0", name="ck_deliveries_spend_nonneg"),
    )
    op.create_index("ix_adastra_deliveries_campaign_id", "adastra_deliveries", ["campaign_id"])
    op.create_index("ix_adastra_deliveries_scope_id", "adastra_deliveries", ["scope_id"])
    op.create_index("ix_adastra_deliveries_ad_id", "adastra_deliveries", ["ad_id"])
    op.create_index("ix_adastra_deliveries_delivery_date", "adastra_deliveries", ["delivery_date"])
    op.create_index("ix_deliveries_camp_date", "adastra_deliveries", ["campaign_id", "delivery_date"])

    op.create_table(
        "adastra_ad_limits",
        sa.Column("limit_id", sa.String(128), primary_key=True),
        sa.Column("scope_id", sa.String(128), sa.ForeignKey("adastra_scopes.scope_id", ondelete="CASCADE"), nullable=False),
        sa.Column("ad_id", sa.String(128), sa.ForeignKey("adastra_ads.ad_id", ondelete="CASCADE"), nullable=False),
        sa.Column("max_spend_usd", sa.Float(), nullable=True),
        sa.Column("remaining_capacity", sa.Float(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("effective_on", sa.String(16), nullable=False),
        sa.Column("reported_on", sa.String(16), nullable=False),
    )
    op.create_index("ix_ad_limits_pair", "adastra_ad_limits", ["scope_id", "ad_id"])

    op.create_table(
        "adastra_outcome_reports",
        sa.Column("report_id", sa.String(128), primary_key=True),
        sa.Column("delivery_id", sa.String(128), sa.ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"), nullable=False),
        sa.Column("event", sa.String(128), nullable=False),
        sa.Column("count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reported_on", sa.String(16), nullable=False),
        sa.Column("settles_on", sa.String(16), nullable=True),
    )
    op.create_index("ix_outcome_del_event", "adastra_outcome_reports", ["delivery_id", "event"])

    op.create_table(
        "adastra_secondary_reports",
        sa.Column("report_id", sa.String(128), primary_key=True),
        sa.Column("delivery_id", sa.String(128), sa.ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"), nullable=False),
        sa.Column("metric", sa.String(128), nullable=False),
        sa.Column("numerator", sa.Integer(), nullable=True),
        sa.Column("denominator", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reported_on", sa.String(16), nullable=False),
        sa.Column("settles_on", sa.String(16), nullable=True),
    )
    op.create_index("ix_secondary_del_metric", "adastra_secondary_reports", ["delivery_id", "metric"])

    op.create_table(
        "adastra_video_segments",
        sa.Column("segment_report_id", sa.String(128), primary_key=True),
        sa.Column("delivery_id", sa.String(128), sa.ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"), nullable=False),
        sa.Column("segment_start_ms", sa.Integer(), nullable=False),
        sa.Column("segment_end_ms", sa.Integer(), nullable=False),
        sa.Column("playbacks_at_start", sa.Integer(), nullable=False),
        sa.Column("playbacks_at_end", sa.Integer(), nullable=False),
        sa.Column("cta_clicks", sa.Integer(), nullable=False),
        sa.Column("reported_on", sa.String(16), nullable=False),
    )
    op.create_index("ix_adastra_video_segments_delivery_id", "adastra_video_segments", ["delivery_id"])

    op.create_table(
        "adastra_ab_tests",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("comparison_id", sa.String(128), nullable=False),
        sa.Column("arm_id", sa.String(128), nullable=False),
        sa.Column("delivery_id", sa.String(128), sa.ForeignKey("adastra_deliveries.delivery_id", ondelete="CASCADE"), nullable=False),
        sa.Column("assignment_method", sa.String(128), nullable=False),
        sa.Column("changed_element", sa.String(256), nullable=False),
        sa.Column("held_fixed", sa.String(256), nullable=False),
        sa.Column("reported_on", sa.String(16), nullable=False),
        sa.UniqueConstraint("comparison_id", "arm_id", "delivery_id", name="uq_ab_comp_arm_del"),
    )
    op.create_index("ix_adastra_ab_tests_comparison_id", "adastra_ab_tests", ["comparison_id"])

    op.create_table(
        "adastra_creative_observations",
        sa.Column("observation_id", sa.String(128), primary_key=True),
        sa.Column("ad_id", sa.String(128), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("media_path", sa.String(512), nullable=False),
        sa.Column("source_type", sa.String(64), nullable=False),
        sa.Column("observation_text", sa.Text(), nullable=False),
        sa.Column("authorized", sa.Boolean(), nullable=False),
        sa.Column("restrictions_json", sa.Text(), nullable=False),
        sa.Column("model_used", sa.String(128), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_adastra_creative_observations_ad_id", "adastra_creative_observations", ["ad_id"])
    op.create_index("ix_adastra_creative_observations_sha256", "adastra_creative_observations", ["sha256"])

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

    op.create_table(
        "adastra_imported_requests",
        sa.Column("case_id", sa.String(128), primary_key=True),
        sa.Column("campaign_id", sa.String(128), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_adastra_imported_requests_campaign_id", "adastra_imported_requests", ["campaign_id"])

    op.create_table(
        "adastra_import_history",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("import_id", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(256), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("imported_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "adastra_decisions",
        sa.Column("decision_id", sa.String(64), primary_key=True),
        sa.Column("case_id", sa.String(128), nullable=False),
        sa.Column("campaign_id", sa.String(128), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("validation_passed", sa.Boolean(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_decisions_fp_valid", "adastra_decisions", ["request_fingerprint", "validation_passed"])
    op.create_index("ix_adastra_decisions_case_id", "adastra_decisions", ["case_id"])
    op.create_index("ix_adastra_decisions_campaign_id", "adastra_decisions", ["campaign_id"])

    op.create_table(
        "adastra_ai_usage_ledger",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("attempt_id", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_adastra_ai_usage_ledger_attempt_id", "adastra_ai_usage_ledger", ["attempt_id"])


def downgrade() -> None:
    op.drop_table("adastra_ai_usage_ledger")
    op.drop_table("adastra_decisions")
    op.drop_table("adastra_import_history")
    op.drop_table("adastra_imported_requests")
    op.drop_table("adastra_guardrails")
    op.drop_table("adastra_creative_observations")
    op.drop_table("adastra_ab_tests")
    op.drop_table("adastra_video_segments")
    op.drop_table("adastra_secondary_reports")
    op.drop_table("adastra_outcome_reports")
    op.drop_table("adastra_ad_limits")
    op.drop_table("adastra_deliveries")
    op.drop_table("adastra_ads")
    op.drop_table("adastra_scopes")
    op.drop_table("adastra_campaigns")
