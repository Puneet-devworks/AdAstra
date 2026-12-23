"""CSV import, validation, and template download routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import PlainTextResponse

from backend.api.dependencies import get_import_service
from backend.auth.rbac import AuthContext, require_workspace_role
from backend.models.schemas import CsvImportResponse, ErrorResponse
from backend.services.import_service import ImportService


router = APIRouter(prefix="/imports", tags=["Imports"])


@router.get("/template", response_class=PlainTextResponse)
def download_csv_template(
    _: AuthContext = Depends(require_workspace_role("Viewer")),
) -> PlainTextResponse:
    """Download a valid CSV import template with required columns."""
    content = ImportService.get_csv_template()
    return PlainTextResponse(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=adastra_import_template.csv"},
    )


@router.post(
    "/csv",
    response_model=CsvImportResponse,
    responses={400: {"model": ErrorResponse}},
)
async def upload_csv(
    file: UploadFile = File(...),
    persist: bool = Query(default=True, description="Persist valid rows as runnable cases."),
    auth: AuthContext = Depends(require_workspace_role("Admin")),
    service: ImportService = Depends(get_import_service),
) -> CsvImportResponse:
    """Validate and optionally import a CSV batch of optimization requests (Admin+ required)."""
    raw = await file.read(service.max_upload_bytes + 1)
    return service.validate_and_import_csv(
        filename=file.filename or "upload.csv",
        raw_bytes=raw,
        persist=persist,
        workspace_id=auth.workspace_id or "ws_demo",
    )
