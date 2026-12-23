"""Normalized domain models for AdAstra Marketing Intelligence & Optimization."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


ObjectiveType = Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"]
ExecutionModeType = Literal["deterministic", "live_ai"]
CreativeSourceType = Literal["deterministic", "fixture_observation", "live_gemini"]
WorkspaceRole = Literal["Owner", "Admin", "Analyst", "Viewer"]

DEMO_WORKSPACE_ID = "ws_demo"


class User(BaseModel):
    user_id: str
    oidc_subject: str
    email: str
    display_name: str = ""
    avatar_url: str | None = None
    created_at: str


class Workspace(BaseModel):
    workspace_id: str
    name: str
    slug: str
    is_demo: bool = False
    created_by: str
    created_at: str


class WorkspaceMembership(BaseModel):
    membership_id: str
    workspace_id: str
    user_id: str
    role: WorkspaceRole
    created_at: str


class WorkspaceInvitation(BaseModel):
    invitation_id: str
    workspace_id: str
    email: str
    role: WorkspaceRole
    invited_by: str
    expires_at: str
    accepted_at: str | None = None
    created_at: str


class Campaign(BaseModel):
    campaign_id: str
    title: str
    objective: ObjectiveType
    success_event: str
    secondary_metric: str
    secondary_operator: Literal["<=", ">="] = "<="
    secondary_limit_pct: float
    brief_content: str = ""
    status: str = "active"


class DeliveryScope(BaseModel):
    scope_id: str
    campaign_id: str
    country: str = ""
    region: str = ""
    platform: str
    audience: str
    language: str = "English"
    eligible: bool = True
    max_spend_usd: float | None = None


class AdVariant(BaseModel):
    ad_id: str
    campaign_id: str
    ad_source: str = "primary"
    headline: str = ""
    ad_copy: str = ""
    media_format: Literal["text_only", "single_image", "multi_image_gallery", "video"] = "text_only"
    media_paths: list[str] = Field(default_factory=list)
    media_asset_count: int = 0


class AdLimit(BaseModel):
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: float | None = None
    remaining_capacity: float | None = None
    reason: str = ""
    effective_on: str
    reported_on: str


class OutcomeReport(BaseModel):
    report_id: str
    delivery_id: str
    event: str
    count: int | None = None
    status: Literal["confirmed", "pending", "unavailable"] = "confirmed"
    reported_on: str
    settles_on: str | None = None


class SecondaryReport(BaseModel):
    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None = None
    denominator: int | None = None
    status: Literal["confirmed", "pending", "unavailable"] = "confirmed"
    reported_on: str
    settles_on: str | None = None


class VideoSegmentMetric(BaseModel):
    segment_report_id: str
    delivery_id: str
    timestamp_range: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int
    reported_on: str


class DeliveryRecord(BaseModel):
    delivery_id: str
    campaign_id: str
    scope_id: str
    ad_id: str
    spend_usd: float
    delivery_date: str
    served_duration_ms: int | None = None


class CreativeObservation(BaseModel):
    observation_id: str
    ad_id: str
    sha256: str
    media_path: str
    source_type: CreativeSourceType = "fixture_observation"
    observation_text: str
    authorized: bool = True
    restrictions: list[str] = Field(default_factory=list)
    model_used: str | None = None
    created_at: str


class ABComparisonArm(BaseModel):
    arm_id: str
    delivery_ids: list[str]
    ad_ids: list[str]
    scope_ids: list[str]
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: str
    is_complete_settled: bool
    pooled_spend_usd: float
    pooled_outcomes: int | None = None
    outcome_count_status: str
    pooled_primary: dict[str, Any] = Field(default_factory=dict)
    pooled_secondary: dict[str, Any] = Field(default_factory=dict)


class ABComparison(BaseModel):
    comparison_id: str
    campaign_id: str
    arms: list[ABComparisonArm] = Field(default_factory=list)


class GuardrailConfig(BaseModel):
    guardrail_id: str
    name: str
    description: str
    enabled: bool = True
    locked: bool = False
    rule_type: Literal[
        "cutoff_enforcement",
        "secondary_metric_limit",
        "creative_authorization",
        "shared_spend_cap",
        "indivisible_booking",
        "positive_net_value",
        "experiment_feasibility",
    ]
    parameters: dict[str, Any] = Field(default_factory=dict)


class OptimizationRequestDomain(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    budget_usd: float = Field(gt=0)
    objective: ObjectiveType
    as_of: str
    success_event: str
    secondary_metric: str
    secondary_operator: Literal["<=", ">="] = "<="
    secondary_limit_pct: float
    outcome_value_usd: float | None = None
    incentive_cost_usd: float = 0.0
    use_live_ai: bool = False


class AllocationItem(BaseModel):
    ad_variant_id: str
    scope: dict[str, str]
    allocation_usd: float


class OptimizationDecision(BaseModel):
    decision_id: str
    workspace_id: str = DEMO_WORKSPACE_ID
    case_id: str
    campaign_id: str
    request_fingerprint: str
    execution_mode: ExecutionModeType
    source_type: str
    provider_used: str = "deterministic"
    model_used: str | None = None
    used_fallback: bool = False
    objective: ObjectiveType
    budget_usd: float
    allocations: list[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float
    projected_outcomes: float | None = None
    projected_net_value_usd: float | None = None
    decision_metrics: dict[str, Any] = Field(default_factory=dict)
    creative_recommendations: list[dict[str, Any]] = Field(default_factory=list)
    comparisons: list[dict[str, Any]] = Field(default_factory=list)
    evidence_refs: list[dict[str, str]] = Field(default_factory=list)
    rationale: str = ""
    validation_passed: bool = True
    validation_errors: list[str] = Field(default_factory=list)
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    rejected_candidates: list[dict[str, Any]] = Field(default_factory=list)
    shared_caps: list[dict[str, Any]] = Field(default_factory=list)
    bounded_uncertainty: dict[str, Any] = Field(default_factory=dict)
    experiment_feasibility: dict[str, Any] = Field(default_factory=dict)
    ai_usage: dict[str, Any] | None = None
    created_at: str
