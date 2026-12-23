"""Creative observations and authorization eligibility routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.api.dependencies import get_campaign_service
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.models.schemas import CreativeListResponse
from backend.services.campaign_service import CampaignService


router = APIRouter(prefix="/creatives", tags=["Creatives"])


@router.get("", response_model=CreativeListResponse)
def list_creatives(
    ad_id: str | None = Query(default=None),
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    service: CampaignService = Depends(get_campaign_service),
) -> CreativeListResponse:
    """List creative observations (fixture or live Gemini) and per-pair eligibility."""
    return service.get_creatives_and_eligibility(
        ad_id=ad_id, workspace_id=auth.workspace_id or "ws_demo"
    )
