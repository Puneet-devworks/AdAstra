"""Provider-independent AI integration interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class AIProvider(ABC):
    """Abstract interface for optimization planning & creative analysis providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier of the provider (e.g., 'deterministic', 'gemini')."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider is ready for inference."""

    @abstractmethod
    def generate_plan(
        self,
        request: dict[str, Any],
        ctx: dict[str, Any],
    ) -> dict[str, Any]:
        """Generate a validated optimization plan and return structured result + usage."""
