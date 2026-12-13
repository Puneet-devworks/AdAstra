"""System capabilities, providers, and execution mode routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.dependencies import get_provider_registry
from backend.config import Settings, get_settings
from backend.models.schemas import ProviderCatalogResponse, SystemCapabilitiesResponse
from backend.providers.registry import ProviderRegistry


router = APIRouter(prefix="/system", tags=["System"])


@router.get("/capabilities", response_model=SystemCapabilitiesResponse)
def get_system_capabilities(
    settings: Settings = Depends(get_settings),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> SystemCapabilitiesResponse:
    """Report execution mode, storage backend, and AI provider capabilities without credentials."""
    live_available = registry.is_live_ai_enabled()
    active_provider = settings.ai_provider if live_available else "deterministic"
    active_model = settings.ai_model or settings.gemini_model
    return SystemCapabilitiesResponse(
        execution_mode=settings.execution_mode,
        storage_backend=settings.storage_backend,
        deterministic_available=True,
        live_ai_available=live_available,
        ai_provider=active_provider,
        gemini_model=active_model,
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
            "provider_agnostic_ai": True,
            "pdf_csv_reports": True,
        },
    )


@router.get("/providers", response_model=ProviderCatalogResponse)
def list_providers(
    settings: Settings = Depends(get_settings),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> ProviderCatalogResponse:
    """Expose configured AI providers, supported models, and capabilities without credentials."""
    return ProviderCatalogResponse(
        active_provider=settings.ai_provider,
        live_ai_enabled=registry.is_live_ai_enabled(),
        providers=registry.list_provider_catalog(),
    )
