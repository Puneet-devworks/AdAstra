"""FastAPI dependency injection providers with application-scoped singletons."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from backend.adapters.base import StorageAdapter
from backend.adapters.local import LocalStorageAdapter
from backend.adapters.postgres import PostgresStorageAdapter
from backend.config import Settings, get_settings
from backend.providers.registry import ProviderRegistry
from backend.services.campaign_service import CampaignService
from backend.services.import_service import ImportService
from backend.services.orchestrator import OptimizationOrchestrator
from backend.services.report_service import ReportService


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


@lru_cache(maxsize=4)
def _cached_registry(
    ai_enabled: bool,
    ai_provider: str,
    ai_model: str | None,
    ai_base_url: str | None,
    gemini_model: str,
    max_api_calls: int,
    max_total_tokens: int,
    max_cost_usd: float,
) -> ProviderRegistry:
    settings = get_settings()
    return ProviderRegistry(settings)


@lru_cache(maxsize=4)
def _cached_orchestrator(adapter_id: int, registry_id: int, adapter: StorageAdapter, registry: ProviderRegistry) -> OptimizationOrchestrator:
    return OptimizationOrchestrator(adapter=adapter, registry=registry)


def get_storage_adapter(settings: Settings = Depends(get_settings)) -> StorageAdapter:
    return _cached_adapter(
        settings.storage_backend,
        settings.local_db_path,
        settings.database_url,
        settings.execution_mode,
    )


def get_provider_registry(settings: Settings = Depends(get_settings)) -> ProviderRegistry:
    return _cached_registry(
        settings.ai_enabled,
        settings.ai_provider,
        settings.ai_model,
        settings.ai_base_url,
        settings.gemini_model,
        settings.max_api_calls,
        settings.max_total_tokens,
        settings.max_cost_usd,
    )


def get_orchestrator(
    adapter: StorageAdapter = Depends(get_storage_adapter),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> OptimizationOrchestrator:
    return _cached_orchestrator(id(adapter), id(registry), adapter, registry)


def get_campaign_service(
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> CampaignService:
    return CampaignService(adapter=adapter)


def get_import_service(
    adapter: StorageAdapter = Depends(get_storage_adapter),
    settings: Settings = Depends(get_settings),
) -> ImportService:
    return ImportService(adapter=adapter, max_upload_bytes=settings.max_upload_bytes)


def get_report_service(
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> ReportService:
    return ReportService(adapter=adapter)
