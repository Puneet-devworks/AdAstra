"""Dashboard metrics and performance trends routes."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.api.dependencies import get_campaign_service
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.models.schemas import DashboardSummaryResponse, ErrorResponse
from backend.services.campaign_service import CampaignService


router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


def _validate_opt_date(val: str | None, field_name: str) -> str | None:
    if val is None:
        return None
    try:
        dt.date.fromisoformat(val)
        return val
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid calendar date for '{field_name}': '{val}'",
        ) from exc


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    responses={422: {"model": ErrorResponse}},
)
def get_dashboard_summary(
    start_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    as_of: str = Query(default="2026-10-15", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    service: CampaignService = Depends(get_campaign_service),
) -> DashboardSummaryResponse:
    """Return engine-computed portfolio metrics, time series, and net value under date/cutoff bounds."""
    _validate_opt_date(start_date, "start_date")
    _validate_opt_date(end_date, "end_date")
    _validate_opt_date(as_of, "as_of")
    return service.get_dashboard_summary(
        start_date=start_date, end_date=end_date, as_of=as_of, workspace_id=auth.workspace_id or "ws_demo"
    )
