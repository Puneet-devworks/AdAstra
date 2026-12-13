"""Optimization execution and decision retrieval routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_orchestrator, get_storage_adapter
from backend.models.domain import OptimizationDecision
from backend.models.schemas import (
    DecisionListResponse,
    ErrorResponse,
    OptimizeRequestSchema,
    OptimizeResponseSchema,
)
from backend.services.orchestrator import OptimizationOrchestrator


router = APIRouter(prefix="/optimizer", tags=["Optimizer"])


@router.post(
    "/run",
    response_model=OptimizeResponseSchema,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def run_optimization(
    payload: OptimizeRequestSchema,
    adapter: StorageAdapter = Depends(get_storage_adapter),
    orchestrator: OptimizationOrchestrator = Depends(get_orchestrator),
) -> OptimizeResponseSchema:
    """Execute constraint-aware budget optimization (deterministic or optional live Gemini)."""
    if adapter.get_campaign(payload.campaign_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campaign '{payload.campaign_id}' not found.",
        )
    try:
        decision, cache_hit = orchestrator.run_optimization(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return OptimizeResponseSchema(
        decision=decision,
        cache_hit=cache_hit,
        execution_mode=decision.execution_mode,
        source_type=decision.source_type,
    )


@router.get("/decisions", response_model=DecisionListResponse)
def list_decisions(
    limit: int = Query(default=50, ge=1, le=200),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> DecisionListResponse:
    """List persisted optimization decisions."""
    decisions = adapter.list_decisions(limit=limit)
    return DecisionListResponse(decisions=decisions, total=len(decisions))


@router.get(
    "/decisions/{decision_id}",
    response_model=OptimizationDecision,
    responses={404: {"model": ErrorResponse}},
)
def get_decision(
    decision_id: str,
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> OptimizationDecision:
    """Retrieve a single persisted optimization decision by ID."""
    decision = adapter.get_decision(decision_id)
    if decision is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Decision '{decision_id}' not found.",
        )
    return decision
