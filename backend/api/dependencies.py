"""FastAPI dependency injection providers."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from backend.adapters.base import StorageAdapter
from backend.adapters.local import LocalStorageAdapter
from backend.adapters.postgres import PostgresStorageAdapter
from backend.config import Settings, get_settings
from backend.providers.deterministic import DeterministicProvider
from backend.providers.gemini import GeminiProvider
from backend.services.campaign_service import CampaignService
from backend.services.import_service import ImportService
from backend.services.orchestrator import OptimizationOrchestrator


@lru_cache(maxsize=1)
def _cached_adapter(
    storage_backend: str,
    local_db_path: str,
    database_url: str | None,
    execution_mode: str,
) -> StorageAdapter:
    seed_demo = execution_mode == "demo"
    if storage_backend == "postgres" and database_url:
        return PostgresStorageAdapter(database_url=database_url, seed_demo=seed_demo)
    return LocalStorageAdapter(db_path=local_db_path, seed_demo=seed_demo)


def get_storage_adapter(settings: Settings = Depends(get_settings)) -> StorageAdapter:
    return _cached_adapter(
        settings.storage_backend,
        settings.local_db_path,
        settings.database_url,
        settings.execution_mode,
    )


def get_gemini_provider(settings: Settings = Depends(get_settings)) -> GeminiProvider:
    return GeminiProvider(
        api_key=settings.gemini_api_key if settings.ai_enabled or settings.gemini_api_key else None,
        model_name=settings.gemini_model,
        fallback_model=settings.gemini_fallback_model,
        max_api_calls=settings.max_api_calls,
        max_total_tokens=settings.max_total_tokens,
        max_cost_usd=settings.max_cost_usd,
    )


def get_orchestrator(
    adapter: StorageAdapter = Depends(get_storage_adapter),
    gemini: GeminiProvider = Depends(get_gemini_provider),
) -> OptimizationOrchestrator:
    return OptimizationOrchestrator(
        adapter=adapter,
        deterministic_provider=DeterministicProvider(),
        gemini_provider=gemini,
    )


def get_campaign_service(
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> CampaignService:
    return CampaignService(adapter=adapter)


def get_import_service(
    adapter: StorageAdapter = Depends(get_storage_adapter),
    settings: Settings = Depends(get_settings),
) -> ImportService:
    return ImportService(adapter=adapter, max_upload_bytes=settings.max_upload_bytes)
