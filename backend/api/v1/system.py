"""System capabilities and execution mode routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.dependencies import get_gemini_provider
from backend.config import Settings, get_settings
from backend.models.schemas import SystemCapabilitiesResponse
from backend.providers.gemini import GeminiProvider


router = APIRouter(prefix="/system", tags=["System"])


@router.get("/capabilities", response_model=SystemCapabilitiesResponse)
def get_system_capabilities(
    settings: Settings = Depends(get_settings),
    gemini: GeminiProvider = Depends(get_gemini_provider),
) -> SystemCapabilitiesResponse:
    """Report execution mode, storage backend, and AI provider capabilities."""
    live_available = gemini.is_configured()
    return SystemCapabilitiesResponse(
        execution_mode=settings.execution_mode,
        storage_backend=settings.storage_backend,
        deterministic_available=True,
        live_ai_available=live_available,
        ai_provider="gemini" if live_available else "deterministic",
        gemini_model=settings.gemini_model,
        objectives_supported=["cost_per_outcome", "max_confirmed_outcomes", "net_value"],
        max_upload_bytes=settings.max_upload_bytes,
        features={
            "shared_spend_caps": True,
            "indivisible_bookings": True,
            "bounded_uncertainty": True,
            "creative_authorization": True,
            "experiment_feasibility": True,
            "csv_import": True,
            "single_flight_cache": True,
        },
    )
