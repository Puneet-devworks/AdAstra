"""FastAPI application entrypoint for AdAstra."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.dependencies import get_provider_registry, get_storage_adapter
from backend.api.v1.router import api_v1_router
from backend.config import Settings, get_settings
from backend.models.schemas import ErrorResponse, HealthResponse, ReadinessResponse


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "AdAstra – AI Marketing Intelligence & Campaign Optimization Platform. "
            "Provides deterministic constraint-aware budget optimization, creative authorization, "
            "A/B experiment feasibility, and optional server-side Gemini inference."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=cfg.cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
        err = ErrorResponse(
            error="http_error",
            message=str(exc.detail),
            details={"status_code": exc.status_code},
        )
        return JSONResponse(status_code=exc.status_code, content=err.model_dump())

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        err = ErrorResponse(
            error="validation_error",
            message="Request validation failed.",
            details=jsonable_encoder(exc.errors()),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=err.model_dump(),
        )

    @application.get("/health", response_model=HealthResponse, tags=["Health"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            app=cfg.app_name,
            version=cfg.app_version,
            environment=cfg.environment,
            execution_mode=cfg.execution_mode,
        )

    @application.get("/ready", response_model=ReadinessResponse, tags=["Health"])
    def ready() -> JSONResponse:
        try:
            adapter = get_storage_adapter(cfg)
            storage_ok = adapter.health_check()
        except Exception:
            adapter = None
            storage_ok = False

        migrations_ok = True
        migration_detail = "local_sqlite"
        if cfg.storage_backend == "postgres":
            if adapter is not None and hasattr(adapter, "migrations_ready"):
                migrations_ok, migration_detail = adapter.migrations_ready()
            else:
                migrations_ok, migration_detail = False, "adapter_unavailable"

        registry = get_provider_registry(cfg)
        ai_configured = registry.is_live_ai_enabled()
        is_ready = bool(storage_ok and migrations_ok)
        payload = ReadinessResponse(
            ready=is_ready,
            storage_backend=cfg.storage_backend,
            storage_ok=storage_ok,
            migrations_ok=migrations_ok,
            migration_detail=migration_detail,
            ai_provider=cfg.ai_provider if ai_configured else "deterministic",
            ai_configured=ai_configured,
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(),
        )

    application.include_router(api_v1_router)
    return application


app = create_app()
