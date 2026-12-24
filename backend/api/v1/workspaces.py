"""Workspace onboarding, switching, membership, and invitation routes."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.adapters.base import StorageAdapter
from backend.api.dependencies import get_storage_adapter
from backend.auth.rbac import AuthContext, get_current_auth, require_workspace_role
from backend.models.domain import WorkspaceInvitation, WorkspaceMembership
from backend.models.schemas import (
    ErrorResponse,
    InvitationCreateRequest,
    MemberRoleUpdateRequest,
    WorkspaceCreateRequest,
    WorkspaceWithRole,
)


router = APIRouter(prefix="/workspaces", tags=["Workspaces"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"
    return f"{base[:48]}-{secrets.token_hex(3)}"


@router.get("", response_model=list[WorkspaceWithRole])
def list_my_workspaces(
    ctx: AuthContext = Depends(get_current_auth),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> list[WorkspaceWithRole]:
    """List workspaces the authenticated user belongs to."""
    return [
        WorkspaceWithRole(workspace=w, role=r)
        for w, r in adapter.list_user_workspaces(ctx.user.user_id)
    ]


@router.post(
    "",
    response_model=WorkspaceWithRole,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse}},
)
def create_workspace(
    payload: WorkspaceCreateRequest,
    ctx: AuthContext = Depends(get_current_auth),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> WorkspaceWithRole:
    """First-login onboarding or new workspace creation (caller becomes Owner)."""
    slug = payload.slug or _slugify(payload.name)
    try:
        ws, mem = adapter.create_workspace(
            name=payload.name.strip(),
            slug=slug,
            owner_user_id=ctx.user.user_id,
            is_demo=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to create workspace: {exc}",
        ) from exc
    if ctx.session_id:
        adapter.set_session_workspace(ctx.session_id, ws.workspace_id)
    return WorkspaceWithRole(workspace=ws, role=mem.role)


@router.post(
    "/{workspace_id}/switch",
    response_model=WorkspaceWithRole,
    responses={403: {"model": ErrorResponse}},
)
def switch_workspace(
    workspace_id: str,
    ctx: AuthContext = Depends(get_current_auth),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> WorkspaceWithRole:
    """Switch active workspace after verifying membership."""
    mem = adapter.get_membership(workspace_id, ctx.user.user_id)
    if mem is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this workspace.",
        )
    if ctx.session_id:
        adapter.set_session_workspace(ctx.session_id, workspace_id)
    ws = next((w for w, _ in adapter.list_user_workspaces(ctx.user.user_id) if w.workspace_id == workspace_id), None)
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    return WorkspaceWithRole(workspace=ws, role=mem.role)


@router.get("/{workspace_id}/members", response_model=list[dict[str, Any]])
def list_members(
    workspace_id: str,
    ctx: AuthContext = Depends(require_workspace_role("Viewer")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> list[dict[str, Any]]:
    """List workspace members (requires membership in target workspace)."""
    if ctx.workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace mismatch.")
    return adapter.list_workspace_members(workspace_id)


@router.patch(
    "/{workspace_id}/members/{target_user_id}",
    response_model=WorkspaceMembership,
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def update_member_role(
    workspace_id: str,
    target_user_id: str,
    payload: MemberRoleUpdateRequest,
    ctx: AuthContext = Depends(require_workspace_role("Admin")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> WorkspaceMembership:
    """Update member role (Admins cannot assign/modify Owner; only Owner can)."""
    if ctx.workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace mismatch.")
    target_mem = adapter.get_membership(workspace_id, target_user_id)
    if target_mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found.")
    if (payload.role == "Owner" or target_mem.role == "Owner") and ctx.role != "Owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace Owner can modify Owner role.",
        )
    if target_mem.role == "Owner" and payload.role != "Owner":
        owners = [m for m in adapter.list_workspace_members(workspace_id) if m.get("role") == "Owner"]
        if len(owners) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote the last Owner of a workspace.",
            )
    updated = adapter.update_member_role(workspace_id, target_user_id, payload.role)
    assert updated is not None
    return updated


@router.post(
    "/{workspace_id}/invitations",
    response_model=dict[str, Any],
    status_code=status.HTTP_201_CREATED,
    responses={403: {"model": ErrorResponse}},
)
def create_invitation(
    workspace_id: str,
    payload: InvitationCreateRequest,
    ctx: AuthContext = Depends(require_workspace_role("Admin")),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> dict[str, Any]:
    """Create a member invitation token (Admin/Owner only)."""
    if ctx.workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace mismatch.")
    if payload.role == "Owner" and ctx.role != "Owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace Owner can invite another Owner.",
        )
    raw_token = secrets.token_urlsafe(24)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7)).isoformat()
    inv = adapter.create_invitation(
        workspace_id=workspace_id,
        email=payload.email.strip(),
        role=payload.role,
        invited_by=ctx.user.user_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    return {"invitation": inv.model_dump(), "invite_token": raw_token}


@router.post(
    "/invitations/{token}/accept",
    response_model=WorkspaceMembership,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def accept_invitation(
    token: str,
    ctx: AuthContext = Depends(get_current_auth),
    adapter: StorageAdapter = Depends(get_storage_adapter),
) -> WorkspaceMembership:
    """Accept an invitation token as the authenticated user."""
    if not ctx.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verified email is required to accept a workspace invitation.",
        )
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    try:
        mem = adapter.accept_invitation(
            token_hash=token_hash,
            user_id=ctx.user.user_id,
            user_email=ctx.user.email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if mem is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found, expired, or already accepted.",
        )
    if ctx.session_id:
        adapter.set_session_workspace(ctx.session_id, mem.workspace_id)
    return mem
