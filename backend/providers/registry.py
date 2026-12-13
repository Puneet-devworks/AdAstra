"""Provider registry, capability catalog, and configuration-driven factory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.config import Settings
from backend.engine.governor import UsageGovernor
from backend.engine.ledger import summarize_ledger_for_governor
from backend.providers.base import AIProvider
from backend.providers.deterministic import DeterministicProvider
from backend.providers.gemini import GeminiProvider
from backend.providers.llm_client import ProviderCapabilities
from backend.providers.openai_compatible import OpenAICompatibleProvider


@dataclass(frozen=True)
class ProviderPreset:
    provider_id: str
    display_name: str
    adapter_kind: str
    default_base_url: str | None
    supported_models: list[str]
    capabilities: ProviderCapabilities
    requires_api_key: bool = True


PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "deterministic": ProviderPreset(
        provider_id="deterministic",
        display_name="Deterministic Engine",
        adapter_kind="deterministic",
        default_base_url=None,
        supported_models=["adastra-deterministic-v1"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=False, video=False),
        requires_api_key=False,
    ),
    "gemini": ProviderPreset(
        provider_id="gemini",
        display_name="Google Gemini",
        adapter_kind="gemini",
        default_base_url=None,
        supported_models=["gemini-2.5-flash", "gemini-2.5-pro"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=True, video=True, thinking=True),
    ),
    "openai": ProviderPreset(
        provider_id="openai",
        display_name="OpenAI",
        adapter_kind="openai_compatible",
        default_base_url="https://api.openai.com/v1",
        supported_models=["gpt-4o-mini", "gpt-4o"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=True, video=False),
    ),
    "openrouter": ProviderPreset(
        provider_id="openrouter",
        display_name="OpenRouter",
        adapter_kind="openai_compatible",
        default_base_url="https://openrouter.ai/api/v1",
        supported_models=["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=True, video=False),
    ),
    "deepseek": ProviderPreset(
        provider_id="deepseek",
        display_name="DeepSeek",
        adapter_kind="openai_compatible",
        default_base_url="https://api.deepseek.com/v1",
        supported_models=["deepseek-chat"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=False, video=False),
    ),
    "groq": ProviderPreset(
        provider_id="groq",
        display_name="Groq",
        adapter_kind="openai_compatible",
        default_base_url="https://api.groq.com/openai/v1",
        supported_models=["llama-3.3-70b-versatile"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=False, video=False),
    ),
    "ollama": ProviderPreset(
        provider_id="ollama",
        display_name="Ollama (Local)",
        adapter_kind="openai_compatible",
        default_base_url="http://localhost:11434/v1",
        supported_models=["llama3.1", "qwen2.5"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=False, video=False),
        requires_api_key=False,
    ),
    "anthropic": ProviderPreset(
        provider_id="anthropic",
        display_name="Anthropic (Extension Point)",
        adapter_kind="extension_point",
        default_base_url="https://api.anthropic.com/v1",
        supported_models=["claude-3-5-sonnet-latest"],
        capabilities=ProviderCapabilities(text=True, structured_output=True, images=True, video=False),
    ),
}


class ProviderRegistry:
    """Manages provider instantiation, capability inspection, and cumulative governance."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        prior = summarize_ledger_for_governor(Path(settings.ledger_path))
        self._governor = UsageGovernor(
            max_api_calls=settings.max_api_calls,
            max_total_tokens=settings.max_total_tokens,
            max_cost_usd=settings.max_cost_usd,
            prior_calls=prior["prior_calls"],
            prior_tokens=prior["prior_tokens"],
            prior_cost_usd=prior["prior_cost_usd"],
            prior_unknown_tokens=prior["prior_unknown_tokens"],
            prior_unknown_cost_usd=prior["prior_unknown_cost_usd"],
        )
        self._custom_providers: dict[str, AIProvider] = {}

    @property
    def governor(self) -> UsageGovernor:
        return self._governor

    def register_provider(self, provider_id: str, provider: AIProvider) -> None:
        """Register a custom/mocked AIProvider instance for dependency injection or testing."""
        self._custom_providers[provider_id] = provider

    def get_deterministic_provider(self) -> DeterministicProvider:
        return DeterministicProvider()

    def build_live_provider(self, provider_id: str | None = None) -> AIProvider | None:
        pid = (provider_id or self._settings.ai_provider or "gemini").lower()
        if pid in self._custom_providers:
            return self._custom_providers[pid]
        if pid == "deterministic":
            return DeterministicProvider()
        if pid == "gemini":
            return GeminiProvider(
                api_key=self._settings.gemini_api_key or self._settings.ai_api_key,
                model_name=self._settings.ai_model or self._settings.gemini_model,
                fallback_model=(
                    self._settings.ai_fallback_model
                    if self._settings.ai_fallback_model is not None
                    else self._settings.gemini_fallback_model
                ),
                governor=self._governor,
                ledger_path=self._settings.ledger_path,
            )
        preset = PROVIDER_PRESETS.get(pid)
        if preset and preset.adapter_kind == "openai_compatible":
            return OpenAICompatibleProvider(
                provider_id=pid,
                base_url=self._settings.ai_base_url or preset.default_base_url or "https://api.openai.com/v1",
                api_key=self._settings.ai_api_key,
                model_name=self._settings.ai_model or preset.supported_models[0],
                fallback_model=self._settings.ai_fallback_model,
                supports_images=preset.capabilities.images,
                supports_video=preset.capabilities.video,
                require_api_key=preset.requires_api_key,
                governor=self._governor,
                ledger_path=self._settings.ledger_path,
            )
        return None

    def is_live_ai_enabled(self, provider_id: str | None = None) -> bool:
        if not self._settings.ai_enabled:
            return False
        prov = self.build_live_provider(provider_id)
        return bool(prov and prov.is_configured())

    def list_provider_catalog(self) -> list[dict[str, Any]]:
        """Expose configured providers, supported models, and capabilities without credentials."""
        active_id = (self._settings.ai_provider or "gemini").lower()
        catalog: list[dict[str, Any]] = []
        for pid, preset in PROVIDER_PRESETS.items():
            prov = self.build_live_provider(pid) if pid not in ("deterministic", "anthropic") else None
            configured = True if pid == "deterministic" else bool(prov and prov.is_configured())
            catalog.append({
                "provider_id": pid,
                "display_name": preset.display_name,
                "adapter_kind": preset.adapter_kind,
                "active": pid == active_id,
                "configured": configured,
                "supported_models": preset.supported_models,
                "capabilities": {
                    "text": preset.capabilities.text,
                    "structured_output": preset.capabilities.structured_output,
                    "images": preset.capabilities.images,
                    "video": preset.capabilities.video,
                    "thinking": preset.capabilities.thinking,
                },
            })
        return catalog
