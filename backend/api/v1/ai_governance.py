"""Workspace-scoped AI usage, quotas, and provider health routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_provider_registry, get_storage_adapter
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.config import Settings, get_settings
from backend.models.schemas import (
    AIProviderHealthResponse,
    AIQuotaConfig,
    AIQuotaUpdateRequest,
    AIUsageSummaryResponse,
    ErrorResponse,
)
from backend.providers.registry import ProviderRegistry


router = APIRouter(prefix="/ai", tags=["AI Governance"])


@router.get("/usage", response_model=AIUsageSummaryResponse)
def get_workspace_ai_usage(
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    settings: Settings = Depends(get_settings),
) -> AIUsageSummaryResponse:
    """Return durable workspace-scoped AI usage, remaining quotas, and reservations."""
    summary = adapter.get_ai_usage_summary(
        workspace_id=auth.workspace_id or "ws_demo",
        default_calls=settings.max_api_calls,
        default_tokens=settings.max_total_tokens,
        default_cost_usd=settings.max_cost_usd,
    )
    return AIUsageSummaryResponse(
        workspace_id=summary["workspace_id"],
        quotas=AIQuotaConfig(**summary["quotas"]),
        used_calls=summary["used_calls"],
        used_tokens=summary["used_tokens"],
        used_cost_usd=summary["used_cost_usd"],
        reserved_calls=summary["reserved_calls"],
        reserved_tokens=summary["reserved_tokens"],
        reserved_cost_usd=summary["reserved_cost_usd"],
        unknown_cost_liability_usd=summary["unknown_cost_liability_usd"],
        remaining_calls=summary["remaining_calls"],
        remaining_tokens=summary["remaining_tokens"],
        remaining_cost_usd=summary["remaining_cost_usd"],
        recent_reservations=summary["recent_reservations"],
    )


@router.get("/quotas", response_model=AIQuotaConfig)
def get_workspace_ai_quotas(
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    settings: Settings = Depends(get_settings),
) -> AIQuotaConfig:
    """Return workspace AI quota limits."""
    q = adapter.get_ai_quota(
        workspace_id=auth.workspace_id or "ws_demo",
        default_calls=settings.max_api_calls,
        default_tokens=settings.max_total_tokens,
        default_cost_usd=settings.max_cost_usd,
    )
    return AIQuotaConfig(**q)


@router.patch(
    "/quotas",
    response_model=AIQuotaConfig,
    responses={400: {"model": ErrorResponse}},
)
def update_workspace_ai_quotas(
    payload: AIQuotaUpdateRequest,
    auth: AuthContext = Depends(require_workspace_role("Admin")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    settings: Settings = Depends(get_settings),
) -> AIQuotaConfig:
    """Update workspace AI quotas (Admin+ required, capped by global limits)."""
    try:
        q = adapter.update_ai_quota(
            auth.workspace_id or "ws_demo",
            payload.model_dump(exclude_none=True),
            global_max_calls=settings.max_api_calls,
            global_max_tokens=settings.max_total_tokens,
            global_max_cost_usd=settings.max_cost_usd,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AIQuotaConfig(**q)


@router.get("/providers/health", response_model=AIProviderHealthResponse)
def get_ai_provider_health(
    _: AuthContext = Depends(require_workspace_role("Viewer")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> AIProviderHealthResponse:
    """Return provider circuit-breaker states and capabilities without credentials."""
    cb_states = adapter.list_provider_health()
    catalog = registry.list_provider_catalog()
    out = []
    for p in catalog:
        pid = p["provider_id"]
        cb = cb_states.get(pid, {"state": "closed", "failure_count": 0, "opened_until": None})
        out.append({
            **p,
            "circuit_state": cb.get("state", "closed"),
            "failure_count": cb.get("failure_count", 0),
            "opened_until": cb.get("opened_until"),
        })
    return AIProviderHealthResponse(providers=out)
