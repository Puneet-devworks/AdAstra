"""OIDC Authorization Code + PKCE authentication, callback, session, and logout routes."""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_oidc_client, get_storage_adapter
from backend.auth.oidc import OIDCClient, OIDCError
from backend.auth.rbac import AuthContext, get_current_auth
from backend.auth.session import SignedTokenCodec
from backend.config import Settings, get_settings
from backend.models.schemas import AuthMeResponse, ErrorResponse, WorkspaceWithRole


router = APIRouter(prefix="/auth", tags=["Auth"])
PKCE_COOKIE_NAME = "adastra_pkce"


def _set_cookie(
    response: Response,
    *,
    name: str,
    value: str,
    max_age: int,
    settings: Settings,
) -> None:
    response.set_cookie(
        key=name,
        value=value,
        max_age=max_age,
        httponly=True,
        secure=(settings.environment in ("production", "staging")),
        samesite="lax",
        path="/",
        domain=settings.session_cookie_domain or None,
    )


def _allowed_origins(settings: Settings) -> set[str]:
    source = settings.oidc_allowed_origins if settings.oidc_allowed_origins else settings.cors_origins
    return {o.strip().rstrip("/") for o in source if o and o.strip() != "*"}


def _resolve_request_origin(request: Request, settings: Settings) -> str | None:
    """Resolve and strictly validate frontend Origin (or Referer origin) against the allowlist."""
    raw = request.headers.get("origin")
    if not raw:
        ref = request.headers.get("referer")
        if ref:
            parsed = urlsplit(ref)
            if parsed.scheme and parsed.netloc:
                raw = f"{parsed.scheme}://{parsed.netloc}"
    if not raw:
        return None
    norm = raw.strip().rstrip("/")
    allowed = _allowed_origins(settings)
    if norm not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized frontend origin.",
        )
    return norm


@router.get("/login")
def login(
    request: Request,
    signup: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    oidc: OIDCClient = Depends(get_oidc_client),
) -> JSONResponse:
    """Initiate OIDC Authorization Code + PKCE login or signup flow."""
    selected_origin = _resolve_request_origin(request, settings)
    redirect_uri = f"{selected_origin}/auth/callback" if selected_origin else settings.oidc_redirect_uri

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = oidc.generate_pkce_pair()
    try:
        auth_url = oidc.build_authorization_url(
            state=state,
            nonce=nonce,
            code_challenge=challenge,
            signup=signup,
            redirect_uri=redirect_uri,
        )
    except OIDCError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    codec = SignedTokenCodec(settings.session_secret)
    pkce_token = codec.encode(
        {
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "origin": selected_origin,
            "redirect_uri": redirect_uri,
        },
        ttl_seconds=600,
    )
    resp = JSONResponse({"authorization_url": auth_url, "state": state})
    _set_cookie(resp, name=PKCE_COOKIE_NAME, value=pkce_token, max_age=600, settings=settings)
    return resp


@router.get("/signup")
def signup(
    request: Request,
    settings: Settings = Depends(get_settings),
    oidc: OIDCClient = Depends(get_oidc_client),
) -> JSONResponse:
    """Initiate OIDC signup flow via centralized auth service."""
    return login(request=request, signup=True, settings=settings, oidc=oidc)


@router.get(
    "/callback",
    response_model=AuthMeResponse,
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}},
)
def oidc_callback(
    request: Request,
    code: str = Query(..., min_length=1),
    state: str = Query(..., min_length=1),
    settings: Settings = Depends(get_settings),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    oidc: OIDCClient = Depends(get_oidc_client),
) -> JSONResponse:
    """Exchange authorization code + PKCE verifier, validate ID token, and issue HttpOnly session."""
    raw_pkce = request.cookies.get(PKCE_COOKIE_NAME)
    codec = SignedTokenCodec(settings.session_secret)
    pkce_data = codec.decode(raw_pkce) if raw_pkce else None
    if not pkce_data or pkce_data.get("state") != state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OIDC PKCE state.",
        )

    bound_origin = pkce_data.get("origin")
    req_origin = _resolve_request_origin(request, settings)
    if bound_origin and req_origin and req_origin != bound_origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="OIDC callback origin does not match login transaction origin.",
        )
    bound_redirect_uri = str(pkce_data.get("redirect_uri") or settings.oidc_redirect_uri)

    try:
        tokens = oidc.exchange_code(
            code=code,
            code_verifier=str(pkce_data["verifier"]),
            redirect_uri=bound_redirect_uri,
        )
        raw_id_token = tokens.get("id_token")
        if not raw_id_token:
            raise OIDCError("Token response missing id_token.")
        claims = oidc.validate_id_token(str(raw_id_token), expected_nonce=str(pkce_data["nonce"]))
    except OIDCError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    user = adapter.upsert_user(
        oidc_subject=str(claims["sub"]),
        email=str(claims.get("email") or f"{claims['sub']}@users.local"),
        display_name=str(claims.get("name") or claims.get("preferred_username") or ""),
        avatar_url=claims.get("picture"),
    )
    workspaces = adapter.list_user_workspaces(user.user_id)
    active_ws = workspaces[0][0].workspace_id if workspaces else None
    active_role = workspaces[0][1] if workspaces else None

    expires_at = (
        dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=settings.session_ttl_seconds)
    ).isoformat()
    sess = adapter.create_session(
        user_id=user.user_id,
        active_workspace_id=active_ws,
        expires_at=expires_at,
    )
    session_cookie = codec.encode(
        {"sid": sess["session_id"], "origin": bound_origin},
        ttl_seconds=settings.session_ttl_seconds,
    )

    me = AuthMeResponse(
        authenticated=True,
        user=user,
        active_workspace_id=active_ws,
        active_role=active_role,
        workspaces=[WorkspaceWithRole(workspace=w, role=r) for w, r in workspaces],
        needs_onboarding=(len(workspaces) == 0),
    )
    csrf_token = secrets.token_urlsafe(24)
    resp = JSONResponse(content=me.model_dump())
    resp.delete_cookie(PKCE_COOKIE_NAME, path="/", domain=settings.session_cookie_domain or None)
    _set_cookie(
        resp,
        name=settings.session_cookie_name,
        value=session_cookie,
        max_age=settings.session_ttl_seconds,
        settings=settings,
    )
    resp.set_cookie(
        key="adastra_csrf",
        value=csrf_token,
        max_age=settings.session_ttl_seconds,
        httponly=False,
        secure=(settings.environment in ("production", "staging")),
        samesite="lax",
        path="/",
        domain=settings.session_cookie_domain or None,
    )
    return resp


@router.get("/me", response_model=AuthMeResponse)
def get_me(
    ctx: AuthContext = Depends(get_current_auth),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> AuthMeResponse:
    """Return authenticated user profile, active workspace, role, and memberships."""
    workspaces = adapter.list_user_workspaces(ctx.user.user_id)
    return AuthMeResponse(
        authenticated=True,
        user=ctx.user,
        active_workspace_id=ctx.workspace_id,
        active_role=ctx.role,
        workspaces=[WorkspaceWithRole(workspace=w, role=r) for w, r in workspaces],
        needs_onboarding=(len(workspaces) == 0 and ctx.workspace_id is None),
    )


@router.post("/logout")
def logout(
    request: Request,
    settings: Settings = Depends(get_settings),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    oidc: OIDCClient = Depends(get_oidc_client),
) -> JSONResponse:
    """Revoke local session, clear HttpOnly cookies, and return allowlisted OIDC logout URL."""
    selected_origin = _resolve_request_origin(request, settings)
    bound_origin: str | None = selected_origin
    raw_cookie = request.cookies.get(settings.session_cookie_name)
    if raw_cookie:
        payload = SignedTokenCodec(settings.session_secret).decode(raw_cookie)
        if payload and payload.get("sid"):
            adapter.revoke_session(str(payload["sid"]))
        if payload and payload.get("origin") and not bound_origin:
            candidate = str(payload["origin"]).rstrip("/")
            if candidate in _allowed_origins(settings):
                bound_origin = candidate
    target_logout = (
        f"{bound_origin}/login" if bound_origin else settings.oidc_post_logout_redirect_uri
    )
    try:
        logout_url = oidc.build_logout_url(post_logout_redirect_uri=target_logout)
    except OIDCError:
        logout_url = target_logout
    resp = JSONResponse({"logged_out": True, "logout_url": logout_url})
    resp.delete_cookie(settings.session_cookie_name, path="/", domain=settings.session_cookie_domain or None)
    resp.delete_cookie("adastra_csrf", path="/", domain=settings.session_cookie_domain or None)
    return resp
