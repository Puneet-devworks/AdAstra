"""Decision history, evidence, validation, and AI usage audit routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_storage_adapter
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.models.schemas import AuditListResponse


router = APIRouter(prefix="/audit", tags=["Audit"])


@router.get("", response_model=AuditListResponse)
def get_audit_trail(
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(require_workspace_role("Viewer")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> AuditListResponse:
    """Return decision history, evidence/validation status, and actual recorded AI usage."""
    ws_id = auth.workspace_id or "ws_demo"
    decisions = adapter.list_decisions(limit=limit, workspace_id=ws_id)
    ledger = adapter.list_ai_usage(limit=limit, workspace_id=ws_id)
    total_tokens = sum(int(e.get("total_tokens") or 0) for e in ledger)
    total_cost = round(sum(float(e.get("estimated_cost_usd") or 0.0) for e in ledger), 6)
    return AuditListResponse(
        decisions=decisions,
        ai_usage_ledger=ledger,
        usage_summary={
            "recorded_attempts": len(ledger),
            "total_tokens": total_tokens,
            "total_estimated_cost_usd": total_cost,
        },
    )
