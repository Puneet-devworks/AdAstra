"""Centralized OIDC client with discovery, PKCE (S256), token exchange, and JWKS validation."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt


class OIDCError(RuntimeError):
    """Raised on OIDC discovery, token exchange, or JWT validation failure."""


class OIDCClient:
    """OIDC client for https://auth.solutioneers.in (client_id: adastra-web)."""

    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        redirect_uri: str,
        post_logout_redirect_uri: str,
        scopes: str = "openid profile email",
        http_client: httpx.Client | None = None,
    ) -> None:
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self.post_logout_redirect_uri = post_logout_redirect_uri
        self.scopes = scopes
        self._http = http_client
        self._discovery_cache: dict[str, Any] | None = None
        self._discovery_fetched_at: float = 0.0
        self._jwks_cache: dict[str, Any] | None = None
        self._jwks_fetched_at: float = 0.0

    def _get_json(self, url: str) -> dict[str, Any]:
        if self._http is not None:
            resp = self._http.get(url, timeout=10.0)
            resp.raise_for_status()
            return resp.json()
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.json()

    def _post_form(self, url: str, data: dict[str, str]) -> dict[str, Any]:
        if self._http is not None:
            resp = self._http.post(url, data=data, timeout=10.0)
            resp.raise_for_status()
            return resp.json()
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, data=data)
            resp.raise_for_status()
            return resp.json()

    def get_discovery(self) -> dict[str, Any]:
        now = time.time()
        if self._discovery_cache is not None and (now - self._discovery_fetched_at) < 3600:
            return self._discovery_cache
        try:
            doc = self._get_json(f"{self.issuer}/.well-known/openid-configuration")
        except Exception as exc:
            raise OIDCError(f"OIDC discovery failed: {exc}") from exc
        if doc.get("issuer", "").rstrip("/") != self.issuer:
            raise OIDCError("OIDC discovery issuer mismatch.")
        self._discovery_cache = doc
        self._discovery_fetched_at = now
        return doc

    def get_jwks(self, force_refresh: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force_refresh and self._jwks_cache is not None and (now - self._jwks_fetched_at) < 1800:
            return self._jwks_cache
        jwks_uri = self.get_discovery().get("jwks_uri")
        if not jwks_uri:
            raise OIDCError("OIDC discovery missing jwks_uri.")
        try:
            jwks = self._get_json(jwks_uri)
        except Exception as exc:
            raise OIDCError(f"Failed to fetch JWKS: {exc}") from exc
        self._jwks_cache = jwks
        self._jwks_fetched_at = now
        return jwks

    @staticmethod
    def generate_pkce_pair() -> tuple[str, str]:
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        return verifier, challenge

    def build_authorization_url(
        self,
        *,
        state: str,
        nonce: str,
        code_challenge: str,
        signup: bool = False,
        redirect_uri: str | None = None,
    ) -> str:
        auth_ep = self.get_discovery()["authorization_endpoint"]
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri or self.redirect_uri,
            "scope": self.scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if signup:
            # SecureFlow (oidc-provider) rejects unsupported prompt=create; use screen_hint=signup
            params["screen_hint"] = "signup"
        return f"{auth_ep}?{urlencode(params)}"

    def build_logout_url(
        self,
        id_token_hint: str | None = None,
        *,
        post_logout_redirect_uri: str | None = None,
    ) -> str:
        doc = self.get_discovery()
        target_logout = post_logout_redirect_uri or self.post_logout_redirect_uri
        end_ep = doc.get("end_session_endpoint")
        if not end_ep:
            return target_logout
        params = {
            "client_id": self.client_id,
            "post_logout_redirect_uri": target_logout,
        }
        if id_token_hint:
            params["id_token_hint"] = id_token_hint
        return f"{end_ep}?{urlencode(params)}"

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str | None = None,
    ) -> dict[str, Any]:
        token_ep = self.get_discovery()["token_endpoint"]
        try:
            return self._post_form(
                token_ep,
                {
                    "grant_type": "authorization_code",
                    "client_id": self.client_id,
                    "code": code,
                    "redirect_uri": redirect_uri or self.redirect_uri,
                    "code_verifier": code_verifier,
                },
            )
        except Exception as exc:
            raise OIDCError(f"OIDC token exchange failed: {exc}") from exc

    def validate_token(
        self,
        token: str,
        *,
        expected_nonce: str | None = None,
        token_kind: str = "any",
    ) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise OIDCError(f"Malformed JWT header: {exc}") from exc

        kid = header.get("kid")
        alg = header.get("alg")
        if alg not in ("RS256", "ES256"):
            raise OIDCError(f"Unsupported JWT algorithm: {alg}")

        jwks = self.get_jwks()
        keys = jwks.get("keys", [])
        matching = [k for k in keys if (not kid or k.get("kid") == kid)]
        if not matching:
            jwks = self.get_jwks(force_refresh=True)
            matching = [k for k in jwks.get("keys", []) if (not kid or k.get("kid") == kid)]
        if not matching:
            raise OIDCError("No matching JWKS key found for token.")

        jwk_obj = jwt.PyJWK.from_dict(matching[0])
        try:
            claims = jwt.decode(
                token,
                jwk_obj.key,
                algorithms=[alg],
                audience=self.client_id,
                issuer=self.issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise OIDCError(f"JWT validation failed: {exc}") from exc

        token_use = str(claims.get("token_use") or header.get("typ") or "").lower()
        if token_kind == "access":
            if token_use == "id" or "nonce" in claims:
                raise OIDCError("ID tokens cannot be used as Bearer API access tokens.")
        elif token_kind == "id":
            if token_use == "access":
                raise OIDCError("Access tokens cannot be used as OIDC ID tokens.")

        if expected_nonce is not None and claims.get("nonce") != expected_nonce:
            raise OIDCError("OIDC nonce mismatch.")
        return claims

    def validate_id_token(self, id_token: str, *, expected_nonce: str | None = None) -> dict[str, Any]:
        return self.validate_token(id_token, expected_nonce=expected_nonce, token_kind="id")

    def validate_access_token(self, access_token: str) -> dict[str, Any]:
        return self.validate_token(access_token, token_kind="access")
