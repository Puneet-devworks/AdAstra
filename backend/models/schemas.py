"""FastAPI Pydantic v2 request/response schemas with Swagger examples."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

from backend.models.domain import (
    ABComparison,
    AdVariant,
    Campaign,
    CreativeObservation,
    CreativeSourceType,
    DeliveryScope,
    ExecutionModeType,
    GuardrailConfig,
    ObjectiveType,
    OptimizationDecision,
    User,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceRole,
)


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: Any = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "error": "validation_error",
                "message": "Invalid optimization request parameters.",
                "details": [{"field": "budget_usd", "issue": "Input should be greater than 0"}],
            }
        }
    }


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app: str
    version: str
    environment: str
    execution_mode: str


class ReadinessResponse(BaseModel):
    ready: bool
    storage_backend: str
    storage_ok: bool
    migrations_ok: bool = True
    migration_detail: str = "not_applicable"
    ai_provider: str
    ai_configured: bool


class SystemCapabilitiesResponse(BaseModel):
    execution_mode: Literal["demo", "live"]
    storage_backend: Literal["local", "postgres"]
    deterministic_available: bool = True
    live_ai_available: bool
    ai_provider: str
    gemini_model: str
    objectives_supported: list[ObjectiveType]
    max_upload_bytes: int
    features: dict[str, bool]


class DashboardSummaryResponse(BaseModel):
    total_campaigns: int
    total_ads: int
    total_scopes: int
    total_decisions: int
    total_historical_spend_usd: float
    total_confirmed_outcomes: int
    avg_cost_per_outcome_usd: float | None = None
    performance_trends: list[dict[str, Any]] = Field(default_factory=list)
    scenario_coverage: list[str] = Field(default_factory=list)


class CampaignListResponse(BaseModel):
    campaigns: list[Campaign]
    total: int


class CampaignDetailResponse(BaseModel):
    campaign: Campaign
    scopes: list[DeliveryScope]
    ads: list[AdVariant]
    deliveries: list[dict[str, Any]]


class OptimizeRequestSchema(BaseModel):
    case_id: str | None = Field(default=None, description="Existing synthetic/imported case ID, or omit for ad-hoc.")
    campaign_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=5)
    budget_usd: float = Field(..., gt=0, le=10_000_000)
    objective: ObjectiveType
    as_of: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    success_event: str = Field(default="qualifying_order", min_length=1)
    secondary_metric: str = Field(default="complaint_rate", min_length=1)
    secondary_operator: Literal["<=", ">="] = "<="
    secondary_limit_pct: float = Field(default=2.0, ge=0, le=100)
    outcome_value_usd: float | None = Field(default=None, ge=0)
    incentive_cost_usd: float = Field(default=0.0, ge=0)
    use_live_ai: bool = Field(
        default=False,
        description="If true and server-side AI is explicitly enabled, runs live AI planning; otherwise deterministic.",
    )

    @field_validator("as_of")
    @classmethod
    def _validate_calendar_date(cls, v: str) -> str:
        dt.date.fromisoformat(v)
        return v

    @field_validator("budget_usd", "secondary_limit_pct", "outcome_value_usd", "incentive_cost_usd")
    @classmethod
    def _validate_finite(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("Numeric value must be finite")
        return v

    @field_validator("as_of")
    @classmethod
    def _validate_exp_date(cls, v: str) -> str:
        dt.date.fromisoformat(v)
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "case_id": "demo_case_01_cpo",
                "campaign_id": "camp_demo_01",
                "question": "Allocate $500 across eligible scopes to minimize cost per qualifying_order with complaint_rate <= 2.0%.",
                "budget_usd": 500.0,
                "objective": "cost_per_outcome",
                "as_of": "2026-10-15",
                "success_event": "qualifying_order",
                "secondary_metric": "complaint_rate",
                "secondary_operator": "<=",
                "secondary_limit_pct": 2.0,
                "outcome_value_usd": 35.0,
                "incentive_cost_usd": 5.0,
                "use_live_ai": False,
            }
        }
    }


class OptimizeResponseSchema(BaseModel):
    decision: OptimizationDecision
    cache_hit: bool = False
    execution_mode: ExecutionModeType
    source_type: str


class DecisionListResponse(BaseModel):
    decisions: list[OptimizationDecision]
    total: int


class CreativeListResponse(BaseModel):
    observations: list[CreativeObservation]
    eligibility_summary: list[dict[str, Any]]


class ExperimentListResponse(BaseModel):
    comparisons: list[ABComparison]
    feasibility_checks: list[dict[str, Any]] = Field(default_factory=list)


class ExperimentFeasibilityRequest(BaseModel):
    campaign_id: str
    question: str = Field(..., min_length=5)
    as_of: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    budget_usd: float = Field(default=500.0, gt=0, le=10_000_000)
    available_inventory_usd: float | None = Field(default=None, ge=0)
    deadline_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("as_of", "deadline_date")
    @classmethod
    def _validate_exp_date(cls, v: str | None) -> str | None:
        if v is not None:
            dt.date.fromisoformat(v)
        return v

    @field_validator("budget_usd", "available_inventory_usd")
    @classmethod
    def _validate_exp_finite(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("Numeric value must be finite")
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "campaign_id": "camp_demo_03",
                "question": "Propose a clean A/B test comparing ad_301 vs ad_302 for 7 days starting 2026-10-16.",
                "as_of": "2026-10-15",
            }
        }
    }


class GuardrailUpdateRequest(BaseModel):
    enabled: bool | None = None
    parameters: dict[str, Any] | None = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "enabled": True,
                "parameters": {"default_secondary_limit_pct": 2.0},
            }
        }
    }


class GuardrailListResponse(BaseModel):
    guardrails: list[GuardrailConfig]


class AuditListResponse(BaseModel):
    decisions: list[OptimizationDecision]
    ai_usage_ledger: list[dict[str, Any]]
    usage_summary: dict[str, Any]


class CsvImportResponse(BaseModel):
    valid: bool
    filename: str
    row_count: int
    imported_cases: int
    import_kind: str = "requests"
    errors: list[str] = Field(default_factory=list)
    preview: list[dict[str, Any]] = Field(default_factory=list)


class ImportHistoryResponse(BaseModel):
    imports: list[dict[str, Any]]


class ProviderCatalogResponse(BaseModel):
    active_provider: str
    live_ai_enabled: bool
    providers: list[dict[str, Any]]


class ReportSummaryResponse(BaseModel):
    decisions: list[OptimizationDecision]
    ai_usage_ledger: list[dict[str, Any]]
    usage_summary: dict[str, Any]
    available_reports: list[dict[str, Any]]


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9-]+$", max_length=80)


class WorkspaceWithRole(BaseModel):
    workspace: Workspace
    role: WorkspaceRole


class AuthMeResponse(BaseModel):
    authenticated: bool
    user: User | None = None
    active_workspace_id: str | None = None
    active_role: WorkspaceRole | None = None
    workspaces: list[WorkspaceWithRole] = Field(default_factory=list)
    needs_onboarding: bool = False


class InvitationCreateRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=256)
    role: WorkspaceRole = "Analyst"


class MemberRoleUpdateRequest(BaseModel):
    role: WorkspaceRole


class AIQuotaConfig(BaseModel):
    workspace_id: str
    max_api_calls: int = Field(ge=0)
    max_total_tokens: int = Field(ge=0)
    max_cost_usd: float = Field(ge=0.0)
    max_concurrent_requests: int = Field(ge=1)
    rate_limit_per_minute: int = Field(ge=1)
    allow_unpriced_models: bool = False
    updated_at: str


class AIQuotaUpdateRequest(BaseModel):
    max_api_calls: int | None = Field(default=None, ge=1)
    max_total_tokens: int | None = Field(default=None, ge=100)
    max_cost_usd: float | None = Field(default=None, ge=0.0)
    max_concurrent_requests: int | None = Field(default=None, ge=1, le=50)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=1000)
    allow_unpriced_models: bool | None = None


class AIUsageSummaryResponse(BaseModel):
    workspace_id: str
    quotas: AIQuotaConfig
    used_calls: int
    used_tokens: int
    used_cost_usd: float
    reserved_calls: int
    reserved_tokens: int
    reserved_cost_usd: float
    unknown_cost_liability_usd: float
    remaining_calls: int
    remaining_tokens: int
    remaining_cost_usd: float
    recent_reservations: list[dict[str, Any]] = Field(default_factory=list)


class AIProviderHealthResponse(BaseModel):
    providers: list[dict[str, Any]]
