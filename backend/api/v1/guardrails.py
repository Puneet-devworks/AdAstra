"""Business guardrail configuration routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from backend.api.dependencies import get_campaign_service
from backend.models.domain import GuardrailConfig
from backend.models.schemas import ErrorResponse, GuardrailListResponse, GuardrailUpdateRequest
from backend.services.campaign_service import CampaignService


router = APIRouter(prefix="/guardrails", tags=["Guardrails"])


@router.get("", response_model=GuardrailListResponse)
def list_guardrails(
    service: CampaignService = Depends(get_campaign_service),
) -> GuardrailListResponse:
    """List persistent business guardrail configurations."""
    return GuardrailListResponse(guardrails=service.list_guardrails())


@router.patch(
    "/{guardrail_id}",
    response_model=GuardrailConfig,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def update_guardrail(
    guardrail_id: str,
    payload: GuardrailUpdateRequest,
    service: CampaignService = Depends(get_campaign_service),
) -> GuardrailConfig:
    """Enable/disable or update parameters for a guardrail configuration."""
    try:
        updated = service.update_guardrail(
            guardrail_id,
            enabled=payload.enabled,
            parameters=payload.parameters,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Guardrail '{guardrail_id}' not found.",
        )
    return updated
