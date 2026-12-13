"""Gemini LLMClient and AIProvider implementation (exclusive Google SDK boundary)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from backend.engine.constraints import validate_plan
from backend.engine.feasibility import evaluate_bounded_uncertainty, evaluate_experiment_feasibility
from backend.engine.governor import UsageGovernor
from backend.engine.ledger import ApiAttemptLedger
from backend.engine.optimizer import extract_economic_terms_from_text, optimize_allocation
from backend.providers.base import AIProvider
from backend.providers.llm_client import (
    LLMClient,
    LLMResponse,
    LLMUsage,
    MediaInput,
    ProviderCapabilities,
    estimate_model_cost_usd,
)


class GeminiLLMClient(LLMClient):
    """Google Gemini implementation of LLMClient (sole module importing google.genai)."""

    def __init__(
        self,
        *,
        api_key: str,
        default_model: str = "gemini-2.5-flash",
        sdk_client: Any = None,
    ) -> None:
        self._api_key = api_key
        self._default_model = default_model
        if sdk_client is not None:
            self._client = sdk_client
        else:
            from google import genai

            self._client = genai.Client(api_key=api_key)

    @property
    def provider_name(self) -> str:
        return "gemini"

    def capabilities(self, model: str | None = None) -> ProviderCapabilities:
        return ProviderCapabilities(
            text=True,
            structured_output=True,
            images=True,
            video=True,
            thinking=True,
        )

    @staticmethod
    def _extract_usage(resp: Any, model_name: str) -> LLMUsage:
        um = getattr(resp, "usage_metadata", None)
        if um is None:
            return LLMUsage(usage_known=False, cost_known=False)
        prompt_t = getattr(um, "prompt_token_count", None)
        cand_t = getattr(um, "candidates_token_count", None)
        thought_t = getattr(um, "thoughts_token_count", None)
        total_t = getattr(um, "total_token_count", None)
        out_t = (cand_t or 0) + (thought_t or 0) if (cand_t is not None or thought_t is not None) else None
        cost, cost_known = estimate_model_cost_usd(model_name, prompt_t, out_t)
        return LLMUsage(
            prompt_tokens=prompt_t,
            candidates_tokens=cand_t,
            thoughts_tokens=thought_t,
            total_tokens=total_t,
            estimated_cost_usd=cost,
            cost_known=cost_known,
            usage_known=(total_t is not None or prompt_t is not None),
        )

    @staticmethod
    def _to_genai_parts(contents: list[MediaInput]) -> list[Any]:
        from google.genai import types

        parts: list[Any] = []
        for item in contents:
            if item.kind == "text":
                parts.append(types.Part.from_text(text=item.text or ""))
            elif item.kind in ("image", "video") and item.data is not None:
                parts.append(
                    types.Part.from_bytes(
                        data=item.data,
                        mime_type=item.mime_type or ("image/png" if item.kind == "image" else "video/mp4"),
                    )
                )
        return parts

    def generate_text(
        self,
        *,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 4096,
    ) -> LLMResponse:
        from google.genai import types

        active_model = model or self._default_model
        cfg = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        resp = self._client.models.generate_content(
            model=active_model,
            contents=[prompt],
            config=cfg,
        )
        return LLMResponse(
            text=(getattr(resp, "text", None) or ""),
            usage=self._extract_usage(resp, active_model),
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
        from google.genai import types

        active_model = model or self._default_model
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "response_mime_type": "application/json",
            "response_schema": response_schema,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if thinking_budget is not None:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)

        resp = self._client.models.generate_content(
            model=active_model,
            contents=self._to_genai_parts(contents),
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        text = getattr(resp, "text", None) or "{}"
        return LLMResponse(
            text=text,
            usage=self._extract_usage(resp, active_model),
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
        from google.genai import types

        active_model = model or self._default_model
        cfg_kwargs: dict[str, Any] = {
            "temperature": 0.1,
            "max_output_tokens": max_output_tokens,
        }
        if thinking_budget is not None:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)

        resp = self._client.models.generate_content(
            model=active_model,
            contents=[prompt, types.Part.from_bytes(data=media_bytes, mime_type=mime_type)],
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        return LLMResponse(
            text=(getattr(resp, "text", None) or "").strip(),
            usage=self._extract_usage(resp, active_model),
            provider=self.provider_name,
            model=active_model,
        )


def _decode_row_to_plan(row: dict[str, Any]) -> dict[str, Any]:
    """Convert run_case CSV-ready row into structured plan dictionary."""
    return {
        "allocations": json.loads(row.get("allocations_json") or "[]"),
        "unallocated_budget_usd": float(row.get("unallocated_budget_usd") or 0.0),
        "decision_metrics": json.loads(row.get("decision_metrics_json") or "[]"),
        "creative_recommendations": json.loads(row.get("creative_recommendations_json") or "[]"),
        "comparisons": json.loads(row.get("comparisons_json") or "[]"),
        "evidence_refs": json.loads(row.get("evidence_refs_json") or "[]"),
        "rationale": str(row.get("rationale") or ""),
    }


class GeminiProvider(AIProvider):
    """Live Gemini inference provider backed by GeminiLLMClient, UsageGovernor, and ApiAttemptLedger."""

    def __init__(
        self,
        *,
        api_key: str | None,
        model_name: str = "gemini-2.5-flash",
        fallback_model: str | None = "gemini-2.5-pro",
        max_api_calls: int = 25,
        max_total_tokens: int = 120_000,
        max_cost_usd: float = 0.50,
        ledger_path: Path | str | None = None,
        governor: UsageGovernor | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip() or None
        self._model_name = model_name
        self._fallback_model = fallback_model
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
        return "gemini"

    def is_configured(self) -> bool:
        return bool(self._api_key or self._llm_client is not None)

    def generate_plan(
        self,
        request: dict[str, Any],
        ctx: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("GEMINI_API_KEY is not configured on the server.")

        from backend.engine.agent import run_case

        client = self._llm_client or GeminiLLMClient(
            api_key=self._api_key or "",
            default_model=self._model_name,
        )
        ledger = ApiAttemptLedger(path=self._ledger_path)
        result = run_case(
            request=request,
            client=client,
            model_name=self._model_name,
            fallback_model=self._fallback_model,
            governor=self._governor,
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
        ledger_entries: list[dict[str, Any]] = []
        if self._ledger_path.is_file():
            for line in self._ledger_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        entry = json.loads(line)
                        if entry.get("case_id") == request.get("case_id"):
                            ledger_entries.append(entry)
                    except Exception:
                        continue

        return {
            "plan": plan,
            "validation": validation,
            "candidates": opt.get("candidates", []),
            "shared_caps": opt.get("shared_caps", []),
            "bounded_uncertainty": evaluate_bounded_uncertainty(ctx),
            "experiment_feasibility": evaluate_experiment_feasibility(ctx),
            "execution_mode": "live_ai",
            "source_type": "live_gemini",
            "ai_usage": {
                "provider": result.get("provider", self.provider_name),
                "model": result.get("model_used", self._model_name),
                "used_fallback": bool(result.get("used_fallback", False)),
                "usages": usages,
                "ledger_entries": ledger_entries,
            },
        }
