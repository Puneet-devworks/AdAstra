"""Abstract data, multi-tenant persistence, and auth/workspace adapter interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from backend.models.domain import (
    ABComparison,
    AdVariant,
    Campaign,
    CreativeObservation,
    DEMO_WORKSPACE_ID,
    DeliveryScope,
    GuardrailConfig,
    OptimizationDecision,
    User,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceRole,
)


class StorageAdapter(ABC):
    """Unified tenant-scoped interface for campaign data, auth/workspaces, and decision persistence."""

    @abstractmethod
    def health_check(self) -> bool:
        """Return True if the storage backend is reachable and initialized."""

    # --- Auth, Users, Workspaces, Memberships, Invitations, Sessions ---

    @abstractmethod
    def upsert_user(
        self,
        *,
        oidc_subject: str,
        email: str,
        display_name: str = "",
        avatar_url: str | None = None,
    ) -> User:
        """Create or update a user by OIDC subject."""

    @abstractmethod
    def get_user(self, user_id: str) -> User | None:
        """Fetch a user by user_id."""

    @abstractmethod
    def create_workspace(
        self,
        *,
        name: str,
        slug: str,
        owner_user_id: str,
        is_demo: bool = False,
    ) -> tuple[Workspace, WorkspaceMembership]:
        """Atomically create a workspace, assign Owner membership, and seed mandatory guardrails."""

    @abstractmethod
    def list_user_workspaces(self, user_id: str) -> list[tuple[Workspace, WorkspaceRole]]:
        """List all workspaces and roles for a user."""

    @abstractmethod
    def get_membership(self, workspace_id: str, user_id: str) -> WorkspaceMembership | None:
        """Return verified membership for (workspace_id, user_id) or None."""

    @abstractmethod
    def list_workspace_members(self, workspace_id: str) -> list[dict[str, Any]]:
        """List members (with user info and role) of a workspace."""

    @abstractmethod
    def update_member_role(
        self,
        workspace_id: str,
        user_id: str,
        role: WorkspaceRole,
    ) -> WorkspaceMembership | None:
        """Update a member's role in a workspace."""

    @abstractmethod
    def create_invitation(
        self,
        *,
        workspace_id: str,
        email: str,
        role: WorkspaceRole,
        invited_by: str,
        token_hash: str,
        expires_at: str,
    ) -> WorkspaceInvitation:
        """Persist a workspace member invitation."""

    @abstractmethod
    def accept_invitation(
        self,
        *,
        token_hash: str,
        user_id: str,
        user_email: str,
    ) -> WorkspaceMembership | None:
        """Accept an invitation by token_hash and grant membership."""

    @abstractmethod
    def create_session(
        self,
        *,
        user_id: str,
        active_workspace_id: str | None,
        expires_at: str,
    ) -> dict[str, Any]:
        """Create a persisted auth session."""

    @abstractmethod
    def get_session(self, session_id: str) -> dict[str, Any] | None:
        """Fetch an active, non-revoked session."""

    @abstractmethod
    def set_session_workspace(self, session_id: str, workspace_id: str) -> None:
        """Update active_workspace_id on a session."""

    @abstractmethod
    def revoke_session(self, session_id: str) -> None:
        """Revoke a session on logout."""

    # --- Tenant-Scoped Business Entities ---

    @abstractmethod
    def list_campaigns(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[Campaign]:
        """List campaigns for workspace."""

    @abstractmethod
    def get_campaign(
        self, campaign_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> Campaign | None:
        """Fetch a single campaign scoped to workspace."""

    @abstractmethod
    def list_scopes(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[DeliveryScope]:
        """List delivery scopes for workspace."""

    @abstractmethod
    def list_ads(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[AdVariant]:
        """List ad variants for workspace."""

    @abstractmethod
    def list_deliveries(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        """List delivery records for workspace."""

    @abstractmethod
    def list_ab_comparisons(
        self, campaign_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[ABComparison]:
        """List reconstructed A/B comparisons for workspace."""

    @abstractmethod
    def list_creative_observations(
        self, ad_id: str | None = None, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[CreativeObservation]:
        """List creative observations for workspace."""

    @abstractmethod
    def save_creative_observation(
        self, obs: CreativeObservation, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        """Persist a creative observation scoped to workspace."""

    @abstractmethod
    def list_guardrails(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[GuardrailConfig]:
        """List business guardrail configurations for workspace."""

    @abstractmethod
    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> GuardrailConfig | None:
        """Update a guardrail configuration for workspace."""

    @abstractmethod
    def list_demo_requests(self, workspace_id: str = DEMO_WORKSPACE_ID) -> list[dict[str, Any]]:
        """Return available optimization request cases for workspace."""

    @abstractmethod
    def get_demo_request(
        self, case_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any] | None:
        """Return a specific request case by case_id scoped to workspace."""

    @abstractmethod
    def save_imported_requests(
        self, rows: list[dict[str, Any]], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> int:
        """Persist imported CSV optimization requests for workspace."""

    @abstractmethod
    def save_imported_evidence(
        self, records: list[dict[str, Any]], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> int:
        """Atomically persist imported campaign/performance evidence records for workspace."""

    @abstractmethod
    def record_import_history(
        self, entry: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        """Persist a CSV import audit entry for workspace."""

    @abstractmethod
    def list_import_history(
        self, limit: int = 50, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        """List CSV import history for workspace."""

    @abstractmethod
    def get_state_revision(
        self, campaign_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, str]:
        """Return deterministic hashes of guardrails, observations, and evidence for cache invalidation."""

    @abstractmethod
    def build_case_context(
        self, request: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> dict[str, Any]:
        """Build cutoff-enforced engine context for a given request scoped to workspace."""

    @abstractmethod
    def save_decision(
        self, decision: OptimizationDecision, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        """Persist an optimization decision scoped to workspace."""

    @abstractmethod
    def save_decision_fenced(
        self,
        decision: OptimizationDecision,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        fence_token: int,
    ) -> bool:
        """Atomically persist a decision and complete its lease only if (owner_id, fence_token) still match."""

    @abstractmethod
    def get_decision(
        self, decision_id: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> OptimizationDecision | None:
        """Retrieve a decision by decision_id scoped to workspace."""

    @abstractmethod
    def get_decision_by_fingerprint(
        self, fingerprint: str, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> OptimizationDecision | None:
        """Retrieve cached decision by request fingerprint scoped to workspace."""

    @abstractmethod
    def list_decisions(
        self, limit: int = 50, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[OptimizationDecision]:
        """List recent optimization decisions scoped to workspace."""

    @abstractmethod
    def append_ai_usage(
        self, entry: dict[str, Any], workspace_id: str = DEMO_WORKSPACE_ID
    ) -> None:
        """Record an AI inference attempt in the audit ledger scoped to workspace."""

    @abstractmethod
    def list_ai_usage(
        self, limit: int = 100, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> list[dict[str, Any]]:
        """List recorded AI inference attempts scoped to workspace."""

    # --- Durable AI Governance, Quotas, Reservations & Provider Health ---

    @abstractmethod
    def get_ai_quota(
        self,
        workspace_id: str = DEMO_WORKSPACE_ID,
        *,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        """Return durable AI quota configuration for workspace."""

    @abstractmethod
    def update_ai_quota(
        self,
        workspace_id: str,
        updates: dict[str, Any],
        *,
        global_max_calls: int = 25,
        global_max_tokens: int = 120000,
        global_max_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        """Update workspace AI quotas (clamped/validated against global caps)."""

    @abstractmethod
    def reserve_ai_budget(
        self,
        *,
        workspace_id: str,
        request_id: str,
        provider: str,
        model: str,
        est_tokens: int,
        est_cost_usd: float,
        global_max_calls: int = 25,
        global_max_tokens: int = 120000,
        global_max_cost_usd: float = 0.50,
        global_max_concurrent: int = 8,
        global_rate_limit_per_minute: int = 60,
    ) -> dict[str, Any]:
        """Atomically reserve AI budget for a request (idempotent by workspace_id+request_id)."""

    @abstractmethod
    def settle_ai_reservation(
        self,
        *,
        reservation_id: str,
        actual_tokens: int | None,
        actual_cost_usd: float | None,
        status: str = "settled",
    ) -> dict[str, Any] | None:
        """Idempotently settle an AI budget reservation."""

    @abstractmethod
    def reconcile_stale_reservations(self, max_age_seconds: int = 300) -> int:
        """Reconcile stale 'reserved' reservations into 'unknown_liability' without releasing budget."""

    @abstractmethod
    def get_ai_usage_summary(
        self,
        workspace_id: str = DEMO_WORKSPACE_ID,
        *,
        default_calls: int = 25,
        default_tokens: int = 120000,
        default_cost_usd: float = 0.50,
    ) -> dict[str, Any]:
        """Compute durable usage, active reservations, unknown-cost liability, and remaining quotas."""

    @abstractmethod
    def list_provider_health(self) -> dict[str, dict[str, Any]]:
        """Return persisted circuit-breaker states keyed by provider_id."""

    @abstractmethod
    def save_provider_health(self, provider_id: str, state: dict[str, Any]) -> None:
        """Persist circuit-breaker state for a provider."""

    @abstractmethod
    def try_acquire_circuit_probe(
        self, provider_id: str, cooldown_seconds: float = 30.0
    ) -> tuple[bool, str]:
        """Atomically check circuit state and acquire exclusive half-open probe if cooldown elapsed."""

    @abstractmethod
    def record_circuit_outcome(
        self,
        provider_id: str,
        *,
        success: bool,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ) -> dict[str, Any]:
        """Atomically record provider outcome, transition circuit state, and clear probe flag."""

    @abstractmethod
    def acquire_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        ttl_seconds: int = 60,
    ) -> dict[str, Any]:
        """Atomically acquire or join a cross-replica single-flight lock for a request fingerprint."""

    @abstractmethod
    def renew_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        fence_token: int,
        ttl_seconds: int = 60,
    ) -> bool:
        """Renew an active single-flight lease only if owner_id and fence_token still match."""

    @abstractmethod
    def complete_inflight_lock(
        self,
        *,
        workspace_id: str,
        fingerprint: str,
        owner_id: str,
        status: str,
        fence_token: int | None = None,
        decision_id: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        """Mark a cross-replica single-flight lock as completed or failed if fence matches."""
