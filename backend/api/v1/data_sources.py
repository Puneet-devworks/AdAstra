"""Data Sources: campaign/performance evidence ingestion, templates, and import history."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import PlainTextResponse

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_import_service, get_storage_adapter
from backend.models.schemas import CsvImportResponse, ErrorResponse, ImportHistoryResponse
from backend.services.import_service import ImportService


router = APIRouter(prefix="/data-sources", tags=["Data Sources"])


@router.get("/imports", response_model=ImportHistoryResponse)
def list_import_history(
    limit: int = Query(default=50, ge=1, le=200),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> ImportHistoryResponse:
    """List persisted CSV import history."""
    return ImportHistoryResponse(imports=adapter.list_import_history(limit=limit))


@router.get("/template", response_class=PlainTextResponse)
def download_data_source_template(
    kind: Literal["requests", "performance"] = Query(default="performance"),
) -> PlainTextResponse:
    """Download a CSV template for performance evidence or optimization requests."""
    content = ImportService.get_csv_template(kind=kind)
    return PlainTextResponse(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=adastra_{kind}_template.csv"},
    )


@router.post(
    "/import",
    response_model=CsvImportResponse,
    responses={400: {"model": ErrorResponse}},
)
async def import_data_source_csv(
    file: UploadFile = File(...),
    kind: Literal["requests", "performance"] = Query(default="performance"),
    persist: bool = Query(default=True),
    service: ImportService = Depends(get_import_service),
) -> CsvImportResponse:
    """Validate and atomically persist performance evidence or optimization request CSVs."""
    raw = await file.read(service.max_upload_bytes + 1)
    return service.validate_and_import_csv(
        filename=file.filename or "upload.csv",
        raw_bytes=raw,
        persist=persist,
        kind=kind,
    )
