"""FastAPI dependency injection providers with application-scoped singletons."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from backend.adapters.base import StorageAdapter
from backend.adapters.local import LocalStorageAdapter
from backend.adapters.postgres import PostgresStorageAdapter
from backend.auth.oidc import OIDCClient
from backend.config import Settings, get_settings
from backend.providers.registry import ProviderRegistry
from backend.services.campaign_service import CampaignService
from backend.services.import_service import ImportService
from backend.services.orchestrator import OptimizationOrchestrator
from backend.services.report_service import ReportService


@lru_cache(maxsize=4)
def _cached_adapter(
    storage_backend: str,
    local_db_path: str,
    database_url: str | None,
    execution_mode: str,
) -> StorageAdapter:
    seed_demo = execution_mode == "demo"
    if storage_backend == "postgres":
        if not database_url:
            raise RuntimeError("ADASTRA_DATABASE_URL is required when storage_backend='postgres'.")
        return PostgresStorageAdapter(database_url=database_url, seed_demo=seed_demo)
    return LocalStorageAdapter(db_path=local_db_path, seed_demo=seed_demo)


_REGISTRY_CACHE: dict[tuple[Any, ...], ProviderRegistry] = {}


def get_provider_registry(settings: Settings = Depends(get_settings)) -> ProviderRegistry:
    key = (
        settings.ai_enabled,
        settings.ai_provider,
        settings.ai_model,
        settings.ai_fallback_model,
        settings.ai_base_url,
        settings.gemini_model,
        settings.gemini_fallback_model,
        settings.ledger_path,
        settings.max_api_calls,
        settings.max_total_tokens,
        settings.max_cost_usd,
    )
    reg = _REGISTRY_CACHE.get(key)
    if reg is None:
        reg = ProviderRegistry(settings)
        _REGISTRY_CACHE[key] = reg
    return reg


_ORCHESTRATOR_CACHE: dict[tuple[int, int], OptimizationOrchestrator] = {}


def get_storage_adapter(settings: Settings = Depends(get_settings)) -> StorageAdapter:
    return _cached_adapter(
        settings.storage_backend,
        settings.local_db_path,
        settings.database_url,
        settings.execution_mode,
    )


def get_orchestrator(
    adapter: StorageAdapter = Depends(get_storage_adapter),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> OptimizationOrchestrator:
    key = (id(adapter), id(registry))
    orch = _ORCHESTRATOR_CACHE.get(key)
    if orch is None:
        orch = OptimizationOrchestrator(adapter=adapter, registry=registry)
        _ORCHESTRATOR_CACHE[key] = orch
    return orch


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


_OIDC_CACHE: dict[tuple[str, str, str], OIDCClient] = {}


def get_oidc_client(settings: Settings = Depends(get_settings)) -> OIDCClient:
    key = (settings.oidc_issuer, settings.oidc_client_id, settings.oidc_redirect_uri)
    client = _OIDC_CACHE.get(key)
    if client is None:
        client = OIDCClient(
            issuer=settings.oidc_issuer,
            client_id=settings.oidc_client_id,
            redirect_uri=settings.oidc_redirect_uri,
            post_logout_redirect_uri=settings.oidc_post_logout_redirect_uri,
            scopes=settings.oidc_scopes,
        )
        _OIDC_CACHE[key] = client
    return client
