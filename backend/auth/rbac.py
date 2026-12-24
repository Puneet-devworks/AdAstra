"""FastAPI authentication and workspace-scoped RBAC dependencies."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request, status

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_oidc_client, get_storage_adapter
from backend.auth.oidc import OIDCClient, OIDCError
from backend.auth.session import SignedTokenCodec
from backend.config import Settings, get_settings
from backend.models.domain import DEMO_WORKSPACE_ID, User, WorkspaceRole


ROLE_LEVELS: dict[WorkspaceRole, int] = {
    "Viewer": 1,
    "Analyst": 2,
    "Admin": 3,
    "Owner": 4,
}


@dataclass(frozen=True)
class AuthContext:
    user: User
    workspace_id: str | None
    role: WorkspaceRole | None
    session_id: str | None = None
    email_verified: bool = True


def get_current_auth(
    request: Request,
    authorization: str | None = Header(default=None),
    x_workspace_id: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    adapter: StorageAdapter = Depends(get_storage_adapter),
    oidc: OIDCClient = Depends(get_oidc_client),
) -> AuthContext:
    """Resolve authenticated user via Bearer JWT (JWKS) or signed HttpOnly session cookie."""
    if not settings.auth_enabled:
        if settings.environment in ("production", "staging"):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication cannot be disabled in production or staging.",
            )
        demo_user = User(
            user_id="usr_dev_bypass",
            oidc_subject="dev_bypass",
            email="dev@adastra.local",
            display_name="Dev Bypass",
            created_at="2026-01-01T00:00:00Z",
        )
        return AuthContext(
            user=demo_user,
            workspace_id=x_workspace_id or DEMO_WORKSPACE_ID,
            role="Owner",
            session_id=None,
        )

    user: User | None = None
    session_id: str | None = None
    session_ws_id: str | None = None
    email_verified: bool = True

    # 1. Bearer access-token validation against OIDC JWKS (rejects ID tokens)
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        try:
            claims = oidc.validate_access_token(token)
        except OIDCError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc
        email_verified = claims.get("email_verified") is not False
        user = adapter.upsert_user(
            oidc_subject=str(claims["sub"]),
            email=str(claims.get("email") or f"{claims['sub']}@users.local"),
            display_name=str(claims.get("name") or claims.get("preferred_username") or ""),
            avatar_url=claims.get("picture"),
        )
    else:
        # 2. Signed HttpOnly session cookie + CSRF check on mutating requests
        raw_cookie = request.cookies.get(settings.session_cookie_name)
        if not raw_cookie:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            csrf_cookie = request.cookies.get("adastra_csrf")
            csrf_header = request.headers.get("X-CSRF-Token")
            if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="CSRF token missing or invalid.",
                )
        codec = SignedTokenCodec(settings.session_secret)
        payload = codec.decode(raw_cookie)
        if not payload or not payload.get("sid"):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session.",
            )
        sess = adapter.get_session(str(payload["sid"]))
        if not sess:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired or revoked.",
            )
        user = adapter.get_user(str(sess["user_id"]))
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User record not found.",
            )
        session_id = str(sess["session_id"])
        session_ws_id = sess.get("active_workspace_id")

    requested_ws = x_workspace_id or session_ws_id
    role: WorkspaceRole | None = None
    verified_ws_id: str | None = None

    if requested_ws:
        # Never trust client-supplied workspace_id alone: verify membership in DB
        mem = adapter.get_membership(requested_ws, user.user_id)
        if mem is not None:
            verified_ws_id = requested_ws
            role = mem.role
        elif x_workspace_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to requested workspace.",
            )

    return AuthContext(
        user=user,
        workspace_id=verified_ws_id,
        role=role,
        session_id=session_id,
        email_verified=email_verified,
    )


def require_workspace_role(min_role: WorkspaceRole):
    """Dependency factory enforcing verified workspace membership and minimum RBAC role."""

    def _checker(ctx: AuthContext = Depends(get_current_auth)) -> AuthContext:
        if not ctx.workspace_id or not ctx.role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Active workspace membership required. Complete workspace onboarding first.",
            )
        if ROLE_LEVELS[ctx.role] < ROLE_LEVELS[min_role]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient workspace permissions. Required role: {min_role}.",
            )
        return ctx

    return _checker
