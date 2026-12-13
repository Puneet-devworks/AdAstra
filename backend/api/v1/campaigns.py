"""Campaigns, advertisements, delivery scopes, and creative assets routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.api.dependencies import get_campaign_service, get_storage_adapter
from backend.adapters.base import StorageAdapter
from backend.models.domain import AdVariant, DeliveryScope
from backend.models.schemas import CampaignDetailResponse, CampaignListResponse, ErrorResponse
from backend.services.campaign_service import CampaignService


router = APIRouter(prefix="/campaigns", tags=["Campaigns"])


@router.get("", response_model=CampaignListResponse)
def list_campaigns(
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> CampaignListResponse:
    """List all configured or synthetic demo campaigns."""
    campaigns = adapter.list_campaigns()
    return CampaignListResponse(campaigns=campaigns, total=len(campaigns))


@router.get(
    "/{campaign_id}",
    response_model=CampaignDetailResponse,
    responses={404: {"model": ErrorResponse}},
)
def get_campaign_detail(
    campaign_id: str,
    service: CampaignService = Depends(get_campaign_service),
) -> CampaignDetailResponse:
    """Retrieve a single campaign with its scopes, ad variants, and deliveries."""
    detail = service.get_campaign_detail(campaign_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Campaign '{campaign_id}' not found.",
        )
    return detail


@router.get("/{campaign_id}/scopes", response_model=list[DeliveryScope])
def list_campaign_scopes(
    campaign_id: str,
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> list[DeliveryScope]:
    """List delivery scopes for a campaign."""
    return adapter.list_scopes(campaign_id=campaign_id)


@router.get("/{campaign_id}/ads", response_model=list[AdVariant])
def list_campaign_ads(
    campaign_id: str,
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> list[AdVariant]:
    """List ad variants and creative assets for a campaign."""
    return adapter.list_ads(campaign_id=campaign_id)


@router.get("/demo/cases", response_model=list[dict[str, Any]])
def list_demo_cases(
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> list[dict[str, Any]]:
    """List available synthetic demo and imported optimization request cases."""
    return adapter.list_demo_requests()
