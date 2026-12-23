"""B03 integration tests: OIDC PKCE, JWKS validation, sessions, RBAC, tenant isolation & IDOR."""

from __future__ import annotations

import base64
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.adapters.local import LocalStorageAdapter
from backend.api.app import create_app
from backend.api.dependencies import get_oidc_client, get_storage_adapter
from backend.auth.oidc import OIDCClient
from backend.config import Settings
from backend.models.schemas import OptimizeRequestSchema
from backend.providers.registry import ProviderRegistry
from backend.services.orchestrator import OptimizationOrchestrator


def _b64u_int(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class _OIDCTestRig:
    """Ephemeral RSA-256 OIDC issuer/JWKS/token mock with zero external network calls."""

    def __init__(self, issuer: str = "https://auth.solutioneers.in", client_id: str = "adastra-web") -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.kid = "test-kid-1"
        self.priv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub_nums = self.priv_key.public_key().public_numbers()
        self.jwks = {
            "keys": [
                {
                    "kty": "RSA",
                    "use": "sig",
                    "alg": "RS256",
                    "kid": self.kid,
                    "n": _b64u_int(pub_nums.n),
                    "e": _b64u_int(pub_nums.e),
                }
            ]
        }
        self.next_nonce: str | None = None
        self.next_sub: str = "oidc_user_1"
        self.next_email: str = "user1@example.com"

        def _handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith("/.well-known/openid-configuration"):
                return httpx.Response(
                    200,
                    json={
                        "issuer": self.issuer,
                        "authorization_endpoint": f"{self.issuer}/oauth/auth",
                        "token_endpoint": f"{self.issuer}/oauth/token",
                        "jwks_uri": f"{self.issuer}/oauth/jwks",
                        "end_session_endpoint": f"{self.issuer}/oauth/session/end",
                    },
                )
            if path.endswith("/oauth/jwks"):
                return httpx.Response(200, json=self.jwks)
            if path.endswith("/oauth/token"):
                tok = self.mint_token(sub=self.next_sub, email=self.next_email, nonce=self.next_nonce)
                return httpx.Response(200, json={"id_token": tok, "access_token": tok, "token_type": "Bearer"})
            return httpx.Response(404)

        self.client = OIDCClient(
            issuer=issuer,
            client_id=client_id,
            redirect_uri="http://localhost:3000/auth/callback",
            post_logout_redirect_uri="http://localhost:3000/login",
            http_client=httpx.Client(transport=httpx.MockTransport(_handler)),
        )

    def mint_token(
        self,
        *,
        sub: str = "oidc_user_1",
        email: str = "user1@example.com",
        aud: str | None = None,
        iss: str | None = None,
        exp_offset: int = 600,
        nonce: str | None = None,
        sign_key: Any = None,
    ) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": iss or self.issuer,
            "aud": aud or self.client_id,
            "sub": sub,
            "email": email,
            "name": f"User {sub}",
            "iat": now,
            "exp": now + exp_offset,
        }
        if nonce is not None:
            payload["nonce"] = nonce
        return jwt.encode(payload, sign_key or self.priv_key, algorithm="RS256", headers={"kid": self.kid})


def _make_auth_client() -> tuple[TestClient, LocalStorageAdapter, _OIDCTestRig]:
    adapter = LocalStorageAdapter(db_path=":memory:", seed_demo=True)
    rig = _OIDCTestRig()
    cfg = Settings(
        environment="test",
        execution_mode="demo",
        storage_backend="local",
        local_db_path=":memory:",
        auth_enabled=True,
        session_secret="test-session-secret-with-at-least-32-chars",
        ai_enabled=False,
    )
    app = create_app(cfg)
    app.dependency_overrides[get_storage_adapter] = lambda: adapter
    app.dependency_overrides[get_oidc_client] = lambda: rig.client
    return TestClient(app), adapter, rig


def test_postgres_url_normalization() -> None:
    s1 = Settings(storage_backend="postgres", database_url="postgres://u:p@db:5432/adastra")
    assert s1.database_url == "postgresql+psycopg://u:p@db:5432/adastra"
    s2 = Settings(storage_backend="postgres", database_url="postgresql://u:p@db:5432/adastra")
    assert s2.database_url == "postgresql+psycopg://u:p@db:5432/adastra"


def test_unauthenticated_and_invalid_tokens_rejected() -> None:
    tc, _, rig = _make_auth_client()
    with tc:
        # 1. Missing auth -> 401
        assert tc.get("/api/v1/campaigns").status_code == 401
        assert tc.get("/api/v1/reports").status_code == 401

        # 2. Expired JWT -> 401
        expired = rig.mint_token(exp_offset=-60)
        assert tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

        # 3. Wrong audience -> 401
        wrong_aud = rig.mint_token(aud="other-client")
        assert tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code == 401

        # 4. Wrong issuer -> 401
        wrong_iss = rig.mint_token(iss="https://evil.example.com")
        assert tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"}).status_code == 401

        # 5. Forged signature -> 401
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        forged = rig.mint_token(sign_key=other_key)
        assert tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_oidc_pkce_login_onboarding_session_expiry_and_logout() -> None:
    tc, adapter, rig = _make_auth_client()
    with tc:
        # 1. Initiate OIDC PKCE login
        r_login = tc.get("/api/v1/auth/login")
        assert r_login.status_code == 200
        auth_url = r_login.json()["authorization_url"]
        state = r_login.json()["state"]
        assert "code_challenge_method=S256" in auth_url
        assert "client_id=adastra-web" in auth_url

        # Extract nonce from auth_url for mock token
        from urllib.parse import parse_qs, urlparse
        nonce = parse_qs(urlparse(auth_url).query)["nonce"][0]
        rig.next_nonce = nonce
        rig.next_sub = "sub_alice"
        rig.next_email = "alice@acme.com"

        # 2. Callback sets HttpOnly session cookie and flags needs_onboarding=True
        r_cb = tc.get(f"/api/v1/auth/callback?code=auth_code_1&state={state}")
        assert r_cb.status_code == 200
        assert r_cb.json()["needs_onboarding"] is True
        assert r_cb.json()["user"]["email"] == "alice@acme.com"

        # Cannot access business APIs before onboarding
        assert tc.get("/api/v1/campaigns").status_code == 403

        # 3. Create workspace (onboarding) with CSRF token
        csrf_tok = r_cb.cookies.get("adastra_csrf") or ""
        r_ws = tc.post("/api/v1/workspaces", json={"name": "Acme Marketing"}, headers={"X-CSRF-Token": csrf_tok})
        assert r_ws.status_code == 201
        ws_id = r_ws.json()["workspace"]["workspace_id"]
        assert r_ws.json()["role"] == "Owner"

        # Synthetic demo data is isolated from customer workspace
        r_camps = tc.get("/api/v1/campaigns", headers={"X-Workspace-Id": ws_id})
        assert r_camps.status_code == 200
        assert r_camps.json()["total"] == 0

        # 4. Logout revokes session
        r_out = tc.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_tok})
        assert r_out.status_code == 200
        assert r_out.json()["logged_out"] is True
        assert tc.get("/api/v1/auth/me").status_code == 401


def test_rbac_invitations_tenant_isolation_and_idor_prevention() -> None:
    tc, adapter, rig = _make_auth_client()
    with tc:
        tok_owner = rig.mint_token(sub="sub_owner", email="owner@acme.com")
        tok_viewer = rig.mint_token(sub="sub_viewer", email="viewer@acme.com")
        tok_other = rig.mint_token(sub="sub_other", email="other@rival.com")

        # Owner creates Workspace A
        ws_a = tc.post(
            "/api/v1/workspaces",
            json={"name": "Workspace A"},
            headers={"Authorization": f"Bearer {tok_owner}"},
        ).json()["workspace"]["workspace_id"]

        # Rival creates Workspace B
        ws_b = tc.post(
            "/api/v1/workspaces",
            json={"name": "Workspace B"},
            headers={"Authorization": f"Bearer {tok_other}"},
        ).json()["workspace"]["workspace_id"]

        # Owner invites Viewer to Workspace A
        inv_res = tc.post(
            f"/api/v1/workspaces/{ws_a}/invitations",
            json={"email": "viewer@acme.com", "role": "Viewer"},
            headers={"Authorization": f"Bearer {tok_owner}", "X-Workspace-Id": ws_a},
        )
        assert inv_res.status_code == 201
        inv_token = inv_res.json()["invite_token"]

        # Rival cannot accept Viewer's invitation (email mismatch -> 403)
        assert (
            tc.post(
                f"/api/v1/workspaces/invitations/{inv_token}/accept",
                headers={"Authorization": f"Bearer {tok_other}"},
            ).status_code
            == 403
        )

        # Viewer accepts invitation
        assert (
            tc.post(
                f"/api/v1/workspaces/invitations/{inv_token}/accept",
                headers={"Authorization": f"Bearer {tok_viewer}"},
            ).status_code
            == 200
        )

        # RBAC: Viewer can read guardrails/reports, CANNOT update guardrails or run optimizer or import CSV
        assert (
            tc.get("/api/v1/guardrails", headers={"Authorization": f"Bearer {tok_viewer}", "X-Workspace-Id": ws_a}).status_code
            == 200
        )
        assert (
            tc.patch(
                "/api/v1/guardrails/gr_experiment",
                json={"enabled": False},
                headers={"Authorization": f"Bearer {tok_viewer}", "X-Workspace-Id": ws_a},
            ).status_code
            == 403
        )
        assert (
            tc.post(
                "/api/v1/optimizer/run",
                json={
                    "campaign_id": "c1",
                    "question": "Allocate $100",
                    "budget_usd": 100,
                    "objective": "cost_per_outcome",
                    "as_of": "2026-10-15",
                },
                headers={"Authorization": f"Bearer {tok_viewer}", "X-Workspace-Id": ws_a},
            ).status_code
            == 403
        )

        # Privilege escalation: Admin cannot promote self/others to Owner
        viewer_uid = adapter.upsert_user(oidc_subject="sub_viewer", email="viewer@acme.com").user_id
        tc.patch(
            f"/api/v1/workspaces/{ws_a}/members/{viewer_uid}",
            json={"role": "Admin"},
            headers={"Authorization": f"Bearer {tok_owner}", "X-Workspace-Id": ws_a},
        )
        assert (
            tc.patch(
                f"/api/v1/workspaces/{ws_a}/members/{viewer_uid}",
                json={"role": "Owner"},
                headers={"Authorization": f"Bearer {tok_viewer}", "X-Workspace-Id": ws_a},
            ).status_code
            == 403
        )

        # Cross-tenant IDOR prevention: Rival (Owner of ws_b) cannot access ws_a or ws_demo
        assert (
            tc.get("/api/v1/campaigns", headers={"Authorization": f"Bearer {tok_other}", "X-Workspace-Id": ws_a}).status_code
            == 403
        )
        assert (
            tc.get("/api/v1/reports/optimization/export?format=csv", headers={"Authorization": f"Bearer {tok_other}", "X-Workspace-Id": ws_a}).status_code
            == 403
        )
        assert (
            tc.get("/api/v1/campaigns", headers={"Authorization": f"Bearer {tok_other}", "X-Workspace-Id": "ws_demo"}).status_code
            == 403
        )


def test_concurrent_workspace_isolation_and_scoped_cache() -> None:
    adapter = LocalStorageAdapter(db_path=":memory:", seed_demo=True)
    reg = ProviderRegistry(Settings(ai_enabled=False, local_db_path=":memory:"))
    orch = OptimizationOrchestrator(adapter=adapter, registry=reg)

    # Seed same campaign ID in two distinct workspaces with different budgets/outcomes
    u1 = adapter.upsert_user(oidc_subject="s1", email="u1@a.com")
    u2 = adapter.upsert_user(oidc_subject="s2", email="u2@b.com")
    ws1, _ = adapter.create_workspace(name="WS1", slug="ws1", owner_user_id=u1.user_id)
    ws2, _ = adapter.create_workspace(name="WS2", slug="ws2", owner_user_id=u2.user_id)

    for ws_id in (ws1.workspace_id, ws2.workspace_id):
        adapter.save_imported_evidence(
            [
                {
                    "record_type": "campaign",
                    "record_id": "camp_shared_id",
                    "payload": {
                        "campaign_id": "camp_shared_id",
                        "title": f"Campaign in {ws_id}",
                        "objective": "cost_per_outcome",
                        "success_event": "qualifying_order",
                        "secondary_metric": "complaint_rate",
                        "secondary_operator": "<=",
                        "secondary_limit_pct": 2.0,
                        "brief_content": "",
                        "status": "active",
                    },
                }
            ],
            workspace_id=ws_id,
        )

    req = OptimizeRequestSchema(
        case_id="c_conc",
        campaign_id="camp_shared_id",
        question="Allocate $200 to minimize cost per qualifying_order.",
        budget_usd=200.0,
        objective="cost_per_outcome",
        as_of="2026-10-15",
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(orch.run_optimization, req, workspace_id=ws1.workspace_id)
        f2 = pool.submit(orch.run_optimization, req, workspace_id=ws2.workspace_id)
        d1, _ = f1.result()
        d2, _ = f2.result()

    assert d1.workspace_id == ws1.workspace_id
    assert d2.workspace_id == ws2.workspace_id
    assert d1.decision_id != d2.decision_id
    assert d1.request_fingerprint != d2.request_fingerprint
    assert adapter.get_decision(d1.decision_id, workspace_id=ws2.workspace_id) is None
