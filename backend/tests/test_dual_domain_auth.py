"""Focused regression tests for dual-domain OIDC origin binding, host-only cookies, and CSRF."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from backend.adapters.local import LocalStorageAdapter
from backend.api.app import create_app
from backend.api.dependencies import get_oidc_client, get_storage_adapter
from backend.auth.oidc import OIDCClient
from backend.config import Settings, get_settings


class _StubOIDC(OIDCClient):
    def __init__(self) -> None:
        super().__init__(
            issuer="https://auth.solutioneers.in",
            client_id="adastra-web",
            redirect_uri="https://adastra.solutioneers.in/auth/callback",
            post_logout_redirect_uri="https://adastra.solutioneers.in/login",
        )
        self.last_exchange_redirect: str | None = None

    def get_discovery(self) -> dict[str, Any]:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": "https://auth.solutioneers.in/oauth/authorize",
            "token_endpoint": "https://auth.solutioneers.in/oauth/token",
            "end_session_endpoint": "https://auth.solutioneers.in/oauth/logout",
            "jwks_uri": "https://auth.solutioneers.in/.well-known/jwks.json",
        }

    def exchange_code(
        self, *, code: str, code_verifier: str, redirect_uri: str | None = None
    ) -> dict[str, Any]:
        self.last_exchange_redirect = redirect_uri
        return {"id_token": "stub.id.token"}

    def validate_id_token(self, token: str, *, expected_nonce: str | None = None) -> dict[str, Any]:
        return {
            "sub": "usr_dual_1",
            "email": "user@solutioneers.in",
            "name": "Dual Domain User",
            "email_verified": True,
        }


def _make_app(tmp_path: Path) -> tuple[TestClient, _StubOIDC]:
    settings = Settings(
        environment="development",
        execution_mode="demo",
        auth_enabled=True,
        session_secret="dual-domain-secret-32-chars-minimum!!",
        session_cookie_domain=None,  # host-only cookies
        oidc_allowed_origins=[
            "https://adastra-5j1.pages.dev",
            "https://adastra.solutioneers.in",
        ],
        cors_origins=[
            "https://adastra-5j1.pages.dev",
            "https://adastra.solutioneers.in",
        ],
    )
    adapter = LocalStorageAdapter(db_path=tmp_path / "dual.db", seed_demo=True)
    oidc = _StubOIDC()
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_storage_adapter] = lambda: adapter
    app.dependency_overrides[get_oidc_client] = lambda: oidc
    return TestClient(app), oidc


def test_dual_domain_login_callback_mutation_csrf_and_logout(tmp_path: Path) -> None:
    for origin in ("https://adastra-5j1.pages.dev", "https://adastra.solutioneers.in"):
        client, oidc = _make_app(tmp_path)

        # 1. Login binds selected origin and redirect_uri into host-only PKCE cookie
        login_resp = client.get("/api/v1/auth/login", headers={"Origin": origin})
        assert login_resp.status_code == 200
        auth_url = login_resp.json()["authorization_url"]
        qs = parse_qs(urlsplit(auth_url).query)
        assert qs["redirect_uri"] == [f"{origin}/auth/callback"]
        state = qs["state"][0]
        # Host-only cookie (no Domain attribute)
        pkce_cookie = login_resp.headers.get("set-cookie", "")
        assert "Domain=" not in pkce_cookie

        # 2. Cross-origin callback replay must be rejected (403)
        other_origin = (
            "https://adastra.solutioneers.in"
            if origin == "https://adastra-5j1.pages.dev"
            else "https://adastra-5j1.pages.dev"
        )
        replay_resp = client.get(
            f"/api/v1/auth/callback?code=abc&state={state}",
            headers={"Origin": other_origin},
        )
        assert replay_resp.status_code == 403

        # 3. Matching origin callback exchanges with bound redirect_uri and sets host-only cookies
        cb_resp = client.get(
            f"/api/v1/auth/callback?code=abc&state={state}",
            headers={"Origin": origin},
        )
        assert cb_resp.status_code == 200
        assert oidc.last_exchange_redirect == f"{origin}/auth/callback"
        assert cb_resp.json()["authenticated"] is True
        set_cookies = cb_resp.headers.get_list("set-cookie")
        assert all("Domain=" not in c for c in set_cookies)
        csrf_token = client.cookies.get("adastra_csrf")
        assert csrf_token

        # 4. Authenticated mutation requires CSRF header (403 without, 201 with)
        no_csrf = client.post(
            "/api/v1/workspaces",
            json={"name": "No CSRF"},
            headers={"Origin": origin},
        )
        assert no_csrf.status_code == 403

        with_csrf = client.post(
            "/api/v1/workspaces",
            json={"name": "Valid WS"},
            headers={"Origin": origin, "X-CSRF-Token": csrf_token},
        )
        assert with_csrf.status_code == 201

        # 5. Logout returns bound post_logout_redirect_uri and clears cookies
        logout_resp = client.post(
            "/api/v1/auth/logout",
            headers={"Origin": origin, "X-CSRF-Token": csrf_token},
        )
        assert logout_resp.status_code == 200
        logout_qs = parse_qs(urlsplit(logout_resp.json()["logout_url"]).query)
        assert logout_qs["post_logout_redirect_uri"] == [f"{origin}/login"]


def test_unauthorized_origins_rejected_on_login_and_logout(tmp_path: Path) -> None:
    client, _ = _make_app(tmp_path)
    for bad_origin in (
        "https://evil.example",
        "https://adastra-5j1.pages.dev.evil.example",
        "https://attacker.solutioneers.in",
    ):
        r_login = client.get("/api/v1/auth/login", headers={"Origin": bad_origin})
        assert r_login.status_code == 403
        r_logout = client.post("/api/v1/auth/logout", headers={"Origin": bad_origin})
        assert r_logout.status_code == 403


def test_signup_omits_unsupported_prompt_create_and_keeps_pkce(tmp_path: Path) -> None:
    client, _ = _make_app(tmp_path)
    for path in ("/api/v1/auth/signup", "/api/v1/auth/login?signup=true"):
        resp = client.get(path, headers={"Origin": "https://adastra-5j1.pages.dev"})
        assert resp.status_code == 200
        qs = parse_qs(urlsplit(resp.json()["authorization_url"]).query)
        assert "prompt" not in qs
        assert qs["screen_hint"] == ["signup"]
        assert qs["code_challenge_method"] == ["S256"]
        assert qs["redirect_uri"] == ["https://adastra-5j1.pages.dev/auth/callback"]
        assert "state" in qs and "nonce" in qs
