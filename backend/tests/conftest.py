"""Shared pytest fixtures for AdAstra backend tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.adapters.local import LocalStorageAdapter
from backend.api.app import create_app
from backend.api.dependencies import get_storage_adapter
from backend.config import Settings, get_settings


@pytest.fixture()
def local_adapter() -> LocalStorageAdapter:
    return LocalStorageAdapter(db_path=":memory:", seed_demo=True)


@pytest.fixture()
def test_settings() -> Settings:
    return Settings(
        environment="test",
        execution_mode="demo",
        storage_backend="local",
        local_db_path=":memory:",
        gemini_api_key=None,
        ai_enabled=False,
        auth_enabled=False,
        max_upload_bytes=1024,  # Small limit for upload-limit tests
    )


@pytest.fixture()
def client(local_adapter: LocalStorageAdapter, test_settings: Settings) -> TestClient:
    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_storage_adapter] = lambda: local_adapter
    with TestClient(app) as tc:
        yield tc
