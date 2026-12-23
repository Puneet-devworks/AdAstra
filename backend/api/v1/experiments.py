"""A/B comparisons and experiment feasibility routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.api.dependencies import get_campaign_service
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.models.schemas import ErrorResponse, ExperimentFeasibilityRequest, ExperimentListResponse
from backend.services.campaign_service import CampaignService


router = APIRouter(prefix="/experiments", tags=["Experiments"])


@router.get("", response_model=ExperimentListResponse)
def list_experiments(
    campaign_id: str | None = Query(default=None),
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    service: CampaignService = Depends(get_campaign_service),
) -> ExperimentListResponse:
    """List reconstructed completed A/B comparisons."""
    comparisons = service.list_experiments(
        campaign_id=campaign_id, workspace_id=auth.workspace_id or "ws_demo"
    )
    return ExperimentListResponse(comparisons=comparisons)


@router.post(
    "/feasibility",
    response_model=dict[str, Any],
    responses={404: {"model": ErrorResponse}},
)
def evaluate_proposed_experiment(
    payload: ExperimentFeasibilityRequest,
    auth: AuthContext = Depends(require_workspace_role("Analyst")),
    service: CampaignService = Depends(get_campaign_service),
) -> dict[str, Any]:
    """Evaluate proposed A/B test feasibility against cutoff and campaign constraints."""
    try:
        return service.check_experiment_feasibility(
            payload, workspace_id=auth.workspace_id or "ws_demo"
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
