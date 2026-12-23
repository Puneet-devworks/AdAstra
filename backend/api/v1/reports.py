"""Reports, audit trail, and CSV/PDF export routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_report_service, get_storage_adapter
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.models.schemas import ReportSummaryResponse
from backend.services.report_service import ReportService, ReportType


router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("", response_model=ReportSummaryResponse)
def get_reports_overview(
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> ReportSummaryResponse:
    """Return decision history, AI usage ledger, and downloadable report descriptors."""
    ws_id = auth.workspace_id or "ws_demo"
    decisions = adapter.list_decisions(limit=limit, workspace_id=ws_id)
    ledger = adapter.list_ai_usage(limit=limit, workspace_id=ws_id)
    total_tokens = sum(int(e.get("total_tokens") or 0) for e in ledger)
    total_cost = round(sum(float(e.get("estimated_cost_usd") or 0.0) for e in ledger), 6)
    return ReportSummaryResponse(
        decisions=decisions,
        ai_usage_ledger=ledger,
        usage_summary={
            "recorded_attempts": len(ledger),
            "total_tokens": total_tokens,
            "total_estimated_cost_usd": total_cost,
        },
        available_reports=[
            {"report_type": "performance", "formats": ["csv", "pdf"]},
            {"report_type": "optimization", "formats": ["csv", "pdf"]},
            {"report_type": "experiment", "formats": ["csv", "pdf"]},
            {"report_type": "audit", "formats": ["csv", "pdf"]},
        ],
    )


@router.get("/{report_type}/export")
def export_report(
    report_type: ReportType,
    format: Literal["csv", "pdf"] = Query(default="csv"),
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    service: ReportService = Depends(get_report_service),
) -> Response:
    """Download a performance, optimization, experiment, or audit report in CSV or PDF."""
    data, media_type, filename = service.export_report(
        report_type, format, workspace_id=auth.workspace_id or "ws_demo"
    )
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
