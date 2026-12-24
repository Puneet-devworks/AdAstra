"""OpenAI-compatible LLMClient and AIProvider (supports OpenAI, OpenRouter, DeepSeek, Groq, Ollama)."""

from __future__ import annotations

import base64
import json
import os
import uuid
from pathlib import Path
from typing import Any

import httpx

from backend.engine.constraints import validate_plan
from backend.engine.feasibility import evaluate_bounded_uncertainty, evaluate_experiment_feasibility
from backend.engine.governor import UsageGovernor
from backend.engine.ledger import ApiAttemptLedger
from backend.engine.optimizer import extract_economic_terms_from_text, optimize_allocation
from backend.providers.base import AIProvider
from backend.providers.gemini import _decode_row_to_plan
from backend.providers.llm_client import (
    LLMClient,
    LLMResponse,
    LLMUsage,
    MediaInput,
    ProviderCapabilities,
    UnsupportedModalityError,
    estimate_model_cost_usd,
)


class OpenAICompatibleLLMClient(LLMClient):
    """Reusable OpenAI-compatible HTTP client using httpx (no extra vendor SDKs)."""

    def __init__(
        self,
        *,
        provider_id: str = "openai_compatible",
        base_url: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        default_model: str = "gpt-4o-mini",
        supports_images: bool = True,
        supports_video: bool = False,
        supports_structured: bool = True,
        timeout_s: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._provider_id = provider_id
        self._base_url = base_url.rstrip("/")
        self._api_key = (api_key or "").strip() or None
        self._default_model = default_model
        self._supports_images = supports_images
        self._supports_video = supports_video
        self._supports_structured = supports_structured
        self._timeout_s = timeout_s
        self._http = http_client

    @property
    def provider_name(self) -> str:
        return self._provider_id

    def capabilities(self, model: str | None = None) -> ProviderCapabilities:
        return ProviderCapabilities(
            text=True,
            structured_output=self._supports_structured,
            images=self._supports_images,
            video=self._supports_video,
            thinking=False,
        )

    def _headers(self) -> dict[str, str]:
        hdrs = {"Content-Type": "application/json"}
        if self._api_key:
            hdrs["Authorization"] = f"Bearer {self._api_key}"
        return hdrs

    def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self._http is not None:
            resp = self._http.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout_s,
            )
            resp.raise_for_status()
            return resp.json()
        with httpx.Client(timeout=self._timeout_s) as client:
            resp = client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    @staticmethod
    def _parse_usage(data: dict[str, Any], model_name: str) -> LLMUsage:
        u = data.get("usage")
        if not isinstance(u, dict):
            return LLMUsage(usage_known=False, cost_known=False)
        prompt_t = u.get("prompt_tokens")
        comp_t = u.get("completion_tokens")
        total_t = u.get("total_tokens")
        cost, cost_known = estimate_model_cost_usd(model_name, prompt_t, comp_t)
        return LLMUsage(
            prompt_tokens=prompt_t,
            candidates_tokens=comp_t,
            thoughts_tokens=None,
            total_tokens=total_t,
            estimated_cost_usd=cost,
            cost_known=cost_known,
            usage_known=(total_t is not None or prompt_t is not None),
        )

    def _to_messages(self, contents: list[MediaInput], system_prompt: str | None) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        user_parts: list[dict[str, Any]] = []
        for item in contents:
            if item.kind == "text":
                user_parts.append({"type": "text", "text": item.text or ""})
            elif item.kind == "image" and item.data is not None:
                if not self._supports_images:
                    raise UnsupportedModalityError(f"Provider '{self._provider_id}' does not support image inputs.")
                b64 = base64.b64encode(item.data).decode("ascii")
                mime = item.mime_type or "image/png"
                user_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            elif item.kind == "video":
                raise UnsupportedModalityError(
                    f"Provider '{self._provider_id}' does not support raw video inputs."
                )

        if len(user_parts) == 1 and user_parts[0]["type"] == "text":
            messages.append({"role": "user", "content": user_parts[0]["text"]})
        else:
            messages.append({"role": "user", "content": user_parts})
        return messages

    def generate_text(
        self,
        *,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 4096,
    ) -> LLMResponse:
        active_model = model or self._default_model
        payload = {
            "model": active_model,
            "messages": self._to_messages([MediaInput(kind="text", text=prompt)], system_prompt),
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        data = self._post_chat(payload)
        text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
        return LLMResponse(
            text=text,
            usage=self._parse_usage(data, active_model),
            provider=self.provider_name,
            model=active_model,
        )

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
        active_model = model or self._default_model
        payload: dict[str, Any] = {
            "model": active_model,
            "messages": self._to_messages(contents, system_prompt),
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        if self._supports_structured:
            payload["response_format"] = {"type": "json_object"}
        data = self._post_chat(payload)
        text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "{}"
        return LLMResponse(
            text=text,
            usage=self._parse_usage(data, active_model),
            provider=self.provider_name,
            model=active_model,
        )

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
        if mime_type.startswith("video/"):
            raise UnsupportedModalityError(
                f"Provider '{self._provider_id}' does not support video inspection."
            )
        if not self._supports_images:
            raise UnsupportedModalityError(
                f"Provider '{self._provider_id}' does not support image inspection."
            )
        active_model = model or self._default_model
        payload = {
            "model": active_model,
            "messages": self._to_messages(
                [
                    MediaInput(kind="text", text=prompt),
                    MediaInput(kind="image", data=media_bytes, mime_type=mime_type),
                ],
                None,
            ),
            "temperature": 0.1,
            "max_tokens": max_output_tokens,
        }
        data = self._post_chat(payload)
        text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
        return LLMResponse(
            text=text.strip(),
            usage=self._parse_usage(data, active_model),
            provider=self.provider_name,
            model=active_model,
        )


class OpenAICompatibleProvider(AIProvider):
    """AIProvider backed by OpenAICompatibleLLMClient."""

    def __init__(
        self,
        *,
        provider_id: str = "openai_compatible",
        base_url: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        model_name: str = "gpt-4o-mini",
        fallback_model: str | None = None,
        supports_images: bool = True,
        supports_video: bool = False,
        require_api_key: bool = True,
        max_api_calls: int = 25,
        max_total_tokens: int = 120_000,
        max_cost_usd: float = 0.50,
        ledger_path: Path | str | None = None,
        governor: UsageGovernor | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._provider_id = provider_id
        self._base_url = base_url
        self._api_key = (api_key or "").strip() or None
        self._model_name = model_name
        self._fallback_model = fallback_model
        self._supports_images = supports_images
        self._supports_video = supports_video
        self._require_api_key = require_api_key
        self._ledger_path = Path(
            ledger_path or os.environ.get("ADASTRA_LEDGER_PATH", "backend/data/api_ledger.jsonl")
        )
        self._governor = governor or UsageGovernor(
            max_api_calls=max_api_calls,
            max_total_tokens=max_total_tokens,
            max_cost_usd=max_cost_usd,
        )
        self._llm_client = llm_client

    @property
    def provider_name(self) -> str:
        return self._provider_id

    def is_configured(self) -> bool:
        if self._llm_client is not None:
            return True
        if not self._require_api_key:
            return bool(self._base_url)
        return bool(self._api_key and self._base_url)

    def generate_plan(
        self,
        request: dict[str, Any],
        ctx: dict[str, Any],
        *,
        governor: UsageGovernor | None = None,
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError(f"Provider '{self._provider_id}' credentials/base URL are not configured.")

        from backend.engine.agent import run_case

        client = self._llm_client or OpenAICompatibleLLMClient(
            provider_id=self._provider_id,
            base_url=self._base_url,
            api_key=self._api_key,
            default_model=self._model_name,
            supports_images=self._supports_images,
            supports_video=self._supports_video,
        )
        run_id = uuid.uuid4().hex[:12]
        ledger = ApiAttemptLedger(path=self._ledger_path, run_id=run_id)
        result = run_case(
            request=request,
            client=client,
            model_name=self._model_name,
            fallback_model=self._fallback_model,
            governor=governor if governor is not None else self._governor,
            ledger=ledger,
            save_trace=False,
            ctx=ctx,
        )

        row = result["row"]
        usages = result.get("usages") or []
        val_status = result.get("validation_status") or {}
        plan = _decode_row_to_plan(row)

        errors, warnings = validate_plan(
            plan.get("allocations", []),
            plan.get("unallocated_budget_usd", 0.0),
            plan.get("decision_metrics", []) if isinstance(plan.get("decision_metrics"), list) else [],
            plan.get("comparisons", []),
            plan.get("evidence_refs", []),
            plan.get("rationale", ""),
            ctx,
            creative_recommendations=plan.get("creative_recommendations", []),
        )
        val_warnings = val_status.get("warnings") or [] if isinstance(val_status, dict) else []
        validation = {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": list(dict.fromkeys([*val_warnings, *warnings])),
            "engine_validation_status": val_status,
        }
        terms = extract_economic_terms_from_text(ctx)
        opt = optimize_allocation(ctx, terms)
        ledger_entries = [
            e for e in ledger.load_entries() if e.get("run_id") == run_id
        ]

        return {
            "plan": plan,
            "validation": validation,
            "candidates": opt.get("candidates", []),
            "shared_caps": opt.get("shared_caps", []),
            "bounded_uncertainty": evaluate_bounded_uncertainty(ctx),
            "experiment_feasibility": evaluate_experiment_feasibility(ctx),
            "execution_mode": "live_ai",
            "source_type": f"live_{self._provider_id}",
            "ai_usage": {
                "provider": result.get("provider", self._provider_id),
                "model": result.get("model_used", self._model_name),
                "used_fallback": bool(result.get("used_fallback", False)),
                "usages": usages,
                "ledger_entries": ledger_entries,
            },
        }
