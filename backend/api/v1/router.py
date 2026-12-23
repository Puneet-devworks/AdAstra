"""Versioned API v1 router."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.v1 import (
    ai_governance,
    audit,
    auth,
    campaigns,
    creatives,
    dashboard,
    data_sources,
    experiments,
    guardrails,
    imports,
    optimizer,
    reports,
    system,
    workspaces,
)


api_v1_router = APIRouter(prefix="/api/v1")

api_v1_router.include_router(auth.router)
api_v1_router.include_router(workspaces.router)
api_v1_router.include_router(ai_governance.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(campaigns.router)
api_v1_router.include_router(optimizer.router)
api_v1_router.include_router(creatives.router)
api_v1_router.include_router(experiments.router)
api_v1_router.include_router(guardrails.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(data_sources.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(imports.router)
api_v1_router.include_router(system.router)
