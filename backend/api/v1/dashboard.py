"""Dashboard metrics and performance trends routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.dependencies import get_campaign_service
from backend.models.schemas import DashboardSummaryResponse
from backend.services.campaign_service import CampaignService


router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    service: CampaignService = Depends(get_campaign_service),
) -> DashboardSummaryResponse:
    """Return engine-computed portfolio metrics, performance trends, and scenario coverage."""
    return service.get_dashboard_summary()
