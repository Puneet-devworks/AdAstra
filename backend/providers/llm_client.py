"""Provider-agnostic LLMClient abstraction, normalized usage, and capability/pricing types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal


class UnsupportedModalityError(RuntimeError):
    """Raised when a requested modality (image/video/structured) is unsupported by the provider/model."""


@dataclass(frozen=True)
class ProviderCapabilities:
    """Declared capabilities of a provider/model combination."""

    text: bool = True
    structured_output: bool = True
    images: bool = False
    video: bool = False
    thinking: bool = False


@dataclass(frozen=True)
class MediaInput:
    """Provider-agnostic multimodal content part."""

    kind: Literal["text", "image", "video"]
    text: str | None = None
    data: bytes | None = None
    mime_type: str | None = None
    label: str | None = None


@dataclass(frozen=True)
class LLMUsage:
    """Normalized token and cost accounting across providers."""

    prompt_tokens: int | None = None
    candidates_tokens: int | None = None
    thoughts_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    cost_known: bool = False
    usage_known: bool = True

    def to_engine_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "candidates_tokens": self.candidates_tokens,
            "thoughts_tokens": self.thoughts_tokens,
            "total_tokens": self.total_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "cost_known": self.cost_known,
            "usage_known": self.usage_known,
        }


@dataclass(frozen=True)
class LLMResponse:
    """Normalized response from any LLMClient."""

    text: str
    parsed: Any = None
    usage: LLMUsage = field(default_factory=LLMUsage)
    provider: str = "unknown"
    model: str = "unknown"
    raw_metadata: dict[str, Any] = field(default_factory=dict)


import os


class UnknownPricingError(RuntimeError):
    """Raised when a paid model has no known pricing and no explicit conservative rate is configured."""


# Explicit per-million-token pricing table (input_usd, output_usd).
# Unknown models return None unless explicit conservative rates are configured.
KNOWN_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-3.5-flash": (0.75, 3.75),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "deepseek-chat": (0.14, 0.28),
}


def get_model_pricing_rates(
    model_name: str,
    *,
    conservative_in_rate: float | None = None,
    conservative_out_rate: float | None = None,
) -> tuple[float, float] | None:
    """Return (input_usd_per_1m, output_usd_per_1m) or None if unknown and no conservative rate is set."""
    if model_name in KNOWN_MODEL_PRICING_PER_1M:
        return KNOWN_MODEL_PRICING_PER_1M[model_name]
    env_in = os.getenv("ADASTRA_UNKNOWN_MODEL_INPUT_RATE")
    env_out = os.getenv("ADASTRA_UNKNOWN_MODEL_OUTPUT_RATE")
    c_in = conservative_in_rate if conservative_in_rate is not None else (float(env_in) if env_in else None)
    c_out = conservative_out_rate if conservative_out_rate is not None else (float(env_out) if env_out else None)
    if c_in is not None and c_out is not None:
        return (float(c_in), float(c_out))
    return None


def estimate_model_cost_usd(
    model_name: str,
    prompt_tokens: int | None,
    output_tokens: int | None,
    *,
    conservative_in_rate: float | None = None,
    conservative_out_rate: float | None = None,
) -> tuple[float | None, bool]:
    """Return (estimated_cost_usd, cost_known). Returns (None, False) for unknown pricing."""
    if prompt_tokens is None or output_tokens is None:
        return None, False
    rates = get_model_pricing_rates(
        model_name,
        conservative_in_rate=conservative_in_rate,
        conservative_out_rate=conservative_out_rate,
    )
    if rates is None:
        return None, False
    in_rate, out_rate = rates
    cost = (prompt_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
    return round(cost, 8), True


class LLMClient(ABC):
    """Provider-independent interface consumed by the engine and services."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Canonical provider name (e.g., 'gemini', 'openai_compatible')."""

    @abstractmethod
    def capabilities(self, model: str | None = None) -> ProviderCapabilities:
        """Return declared capabilities for the given model."""

    @abstractmethod
    def generate_text(
        self,
        *,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 4096,
    ) -> LLMResponse:
        """Generate plain text output."""

    @abstractmethod
    def generate_structured(
        self,
        *,
        contents: list[MediaInput],
        response_schema: type[Any],
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 4096,
        thinking_budget: int | None = None,
    ) -> LLMResponse:
        """Generate schema-validated structured output from multimodal or text inputs."""

    @abstractmethod
    def inspect_media(
        self,
        *,
        prompt: str,
        media_bytes: bytes,
        mime_type: str,
        model: str | None = None,
        max_output_tokens: int = 512,
        thinking_budget: int | None = None,
    ) -> LLMResponse:
        """Inspect an image or video asset and return factual textual observations."""
