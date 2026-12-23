"""Application configuration via environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Server-side configuration for AdAstra backend."""

    model_config = SettingsConfigDict(
        env_prefix="ADASTRA_",
        env_file=(str(BACKEND_DIR / ".env"), str(REPO_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AdAstra AI Marketing Intelligence API"
    app_version: str = "1.0.0"
    environment: Literal["development", "staging", "production", "test"] = "development"
    execution_mode: Literal["demo", "live"] = "demo"

    # Persistence
    storage_backend: Literal["local", "postgres"] = "local"
    local_db_path: str = str(BACKEND_DIR / "data" / "adastra_local.sqlite")
    database_url: str | None = None

    # CORS
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    cors_allow_credentials: bool = True

    # Upload & file safety
    max_upload_bytes: int = 5 * 1024 * 1024  # 5 MB
    allowed_csv_extensions: list[str] = Field(default_factory=lambda: [".csv"])

    # AI Provider (server-side only; public live inference disabled by default)
    ai_enabled: bool = False
    ai_provider: str = "gemini"
    ai_model: str | None = None
    ai_fallback_model: str | None = None
    ai_base_url: str | None = None
    ai_api_key: str | None = None
    gemini_api_key: str | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    gemini_model: str = "gemini-2.5-flash"
    gemini_fallback_model: str | None = "gemini-2.5-pro"
    ledger_path: str = str(BACKEND_DIR / "data" / "api_ledger.jsonl")
    max_api_calls: int = 25
    max_total_tokens: int = 120_000
    max_cost_usd: float = 0.50

    @model_validator(mode="after")
    def _validate_production_config(self) -> "Settings":
        if self.storage_backend == "postgres":
            if not self.database_url or not self.database_url.startswith("postgresql"):
                raise ValueError(
                    "ADASTRA_DATABASE_URL (postgresql+psycopg://...) is required when ADASTRA_STORAGE_BACKEND=postgres."
                )
        if self.environment == "production":
            if self.storage_backend != "postgres":
                raise ValueError("Production environment requires ADASTRA_STORAGE_BACKEND=postgres (no local fallback).")
            if self.execution_mode == "demo":
                raise ValueError("Production environment cannot run with ADASTRA_EXECUTION_MODE=demo.")
            if "*" in self.cors_origins and self.cors_allow_credentials:
                raise ValueError("Wildcard CORS origins cannot be combined with cors_allow_credentials=True in production.")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
