"""Abstract data and persistence adapter interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from backend.models.domain import (
    ABComparison,
    AdVariant,
    Campaign,
    CreativeObservation,
    DeliveryScope,
    GuardrailConfig,
    OptimizationDecision,
)


class StorageAdapter(ABC):
    """Unified interface for campaign data retrieval and decision persistence."""

    @abstractmethod
    def health_check(self) -> bool:
        """Return True if the storage backend is reachable and initialized."""

    @abstractmethod
    def list_campaigns(self) -> list[Campaign]:
        """List all campaigns."""

    @abstractmethod
    def get_campaign(self, campaign_id: str) -> Campaign | None:
        """Fetch a single campaign by ID."""

    @abstractmethod
    def list_scopes(self, campaign_id: str | None = None) -> list[DeliveryScope]:
        """List delivery scopes, optionally filtered by campaign."""

    @abstractmethod
    def list_ads(self, campaign_id: str | None = None) -> list[AdVariant]:
        """List ad variants, optionally filtered by campaign."""

    @abstractmethod
    def list_deliveries(self, campaign_id: str | None = None) -> list[dict[str, Any]]:
        """List delivery records."""

    @abstractmethod
    def list_ab_comparisons(self, campaign_id: str | None = None) -> list[ABComparison]:
        """List reconstructed A/B comparisons."""

    @abstractmethod
    def list_creative_observations(self, ad_id: str | None = None) -> list[CreativeObservation]:
        """List creative observations (fixture or live Gemini)."""

    @abstractmethod
    def save_creative_observation(self, obs: CreativeObservation) -> None:
        """Persist a creative observation."""

    @abstractmethod
    def list_guardrails(self) -> list[GuardrailConfig]:
        """List business guardrail configurations."""

    @abstractmethod
    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> GuardrailConfig | None:
        """Update a guardrail configuration."""

    @abstractmethod
    def list_demo_requests(self) -> list[dict[str, Any]]:
        """Return available demo/imported optimization request cases."""

    @abstractmethod
    def get_demo_request(self, case_id: str) -> dict[str, Any] | None:
        """Return a specific request case by case_id."""

    @abstractmethod
    def save_imported_requests(self, rows: list[dict[str, Any]]) -> int:
        """Persist imported CSV optimization requests."""

    @abstractmethod
    def save_imported_evidence(self, records: list[dict[str, Any]]) -> int:
        """Atomically persist imported campaign/performance evidence records."""

    @abstractmethod
    def record_import_history(self, entry: dict[str, Any]) -> None:
        """Persist a CSV import audit entry."""

    @abstractmethod
    def list_import_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """List CSV import history."""

    @abstractmethod
    def get_state_revision(self, campaign_id: str) -> dict[str, str]:
        """Return deterministic hashes of guardrails, observations, and evidence for cache invalidation."""

    @abstractmethod
    def build_case_context(self, request: dict[str, Any]) -> dict[str, Any]:
        """Build cutoff-enforced engine context for a given request."""

    @abstractmethod
    def save_decision(self, decision: OptimizationDecision) -> None:
        """Persist an optimization decision."""

    @abstractmethod
    def get_decision(self, decision_id: str) -> OptimizationDecision | None:
        """Retrieve a decision by decision_id."""

    @abstractmethod
    def get_decision_by_fingerprint(self, fingerprint: str) -> OptimizationDecision | None:
        """Retrieve cached decision by request fingerprint."""

    @abstractmethod
    def list_decisions(self, limit: int = 50) -> list[OptimizationDecision]:
        """List recent optimization decisions."""

    @abstractmethod
    def append_ai_usage(self, entry: dict[str, Any]) -> None:
        """Record an AI inference attempt in the audit ledger."""

    @abstractmethod
    def list_ai_usage(self, limit: int = 100) -> list[dict[str, Any]]:
        """List recorded AI inference attempts."""
