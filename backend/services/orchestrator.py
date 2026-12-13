"""Optimization orchestration service with application-scoped single-flight and rich cache keys."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
import uuid
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.engine.tools import INSPECTION_PROMPT_VERSION
from backend.models.domain import AllocationItem, OptimizationDecision
from backend.models.schemas import OptimizeRequestSchema
from backend.providers.registry import ProviderRegistry


ENGINE_REVISION = "adastra-engine-v1.1"


class OptimizationOrchestrator:
    """Coordinates deterministic and provider-agnostic live AI optimization."""

    def __init__(
        self,
        adapter: StorageAdapter,
        registry: ProviderRegistry,
    ) -> None:
        self._adapter = adapter
        self._registry = registry
        self._inflight_lock = threading.Lock()
        self._inflight_flights: dict[str, dict[str, Any]] = {}

    def compute_fingerprint(
        self,
        req_dict: dict[str, Any],
        *,
        use_live_ai: bool,
        provider_id: str,
        model_name: str,
        state_rev: dict[str, str],
    ) -> str:
        payload = json.dumps(
            {
                "engine_revision": ENGINE_REVISION,
                "prompt_version": INSPECTION_PROMPT_VERSION,
                "use_live_ai": use_live_ai,
                "provider_id": provider_id,
                "model_name": model_name,
                "state_rev": state_rev,
                "request": {
                    k: req_dict.get(k)
                    for k in (
                        "campaign_id",
                        "question",
                        "budget_usd",
                        "objective",
                        "as_of",
                        "success_event",
                        "secondary_metric",
                        "secondary_operator",
                        "secondary_limit_pct",
                        "outcome_value_usd",
                        "incentive_cost_usd",
                    )
                },
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def run_optimization(self, payload: OptimizeRequestSchema) -> tuple[OptimizationDecision, bool]:
        """Execute optimization with single-flight deduplication and revision-aware caching."""
        if payload.use_live_ai:
            if not self._registry.is_live_ai_enabled():
                raise ValueError(
                    "Live AI inference is disabled or provider credentials are not configured on the server."
                )
            provider = self._registry.build_live_provider()
            if provider is None or not provider.is_configured():
                raise ValueError("Configured live AI provider is unavailable.")
            use_live = True
            provider_id = provider.provider_name
            model_name = getattr(provider, "_model_name", "live-default")
        else:
            provider = self._registry.get_deterministic_provider()
            use_live = False
            provider_id = provider.provider_name
            model_name = "adastra-deterministic-v1"

        req_dict = payload.model_dump()
        req_dict["case_id"] = payload.case_id or f"adhoc_{uuid.uuid4().hex[:8]}"
        state_rev = self._adapter.get_state_revision(req_dict["campaign_id"])
        fp = self.compute_fingerprint(
            req_dict,
            use_live_ai=use_live,
            provider_id=provider_id,
            model_name=model_name,
            state_rev=state_rev,
        )

        # Fast-path cache check (only returns validation_passed=True decisions)
        cached = self._adapter.get_decision_by_fingerprint(fp)
        if cached is not None and cached.validation_passed:
            return cached, True

        # Single-flight coordination across concurrent HTTP requests
        is_leader = False
        with self._inflight_lock:
            flight = self._inflight_flights.get(fp)
            if flight is None:
                flight = {"event": threading.Event(), "error": None, "decision": None}
                self._inflight_flights[fp] = flight
                is_leader = True

        if not is_leader:
            if not flight["event"].wait(timeout=60.0):
                raise TimeoutError("Timed out waiting for concurrent optimization request.")
            if flight["error"] is not None:
                raise flight["error"]
            if flight["decision"] is not None:
                return flight["decision"], True
            cached = self._adapter.get_decision_by_fingerprint(fp)
            if cached is not None and cached.validation_passed:
                return cached, True
            raise RuntimeError("Concurrent optimization finished without producing a decision.")

        try:
            ctx = self._adapter.build_case_context(req_dict)
            guardrails = self._adapter.list_guardrails()
            if use_live:
                result = provider.generate_plan(req_dict, ctx)
            else:
                result = provider.generate_plan(req_dict, ctx, guardrails=guardrails)

            plan = result["plan"]
            validation = result["validation"]
            now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
            ai_usage = result.get("ai_usage")

            raw_dm = plan.get("decision_metrics", {})
            norm_dm = raw_dm if isinstance(raw_dm, dict) else {"pair_metrics": raw_dm}

            decision = OptimizationDecision(
                decision_id=f"dec_{uuid.uuid4().hex[:12]}",
                case_id=req_dict["case_id"],
                campaign_id=req_dict["campaign_id"],
                request_fingerprint=fp,
                execution_mode=result["execution_mode"],
                source_type=result["source_type"],
                provider_used=result.get("provider_used", provider_id),
                model_used=result.get("model_used", model_name),
                used_fallback=bool(result.get("used_fallback", False)),
                objective=req_dict["objective"],
                budget_usd=float(req_dict["budget_usd"]),
                allocations=[AllocationItem(**a) for a in plan.get("allocations", [])],
                unallocated_budget_usd=float(plan.get("unallocated_budget_usd", 0.0)),
                projected_outcomes=result.get("projected_outcomes"),
                projected_net_value_usd=result.get("projected_net_value_usd"),
                decision_metrics=norm_dm,
                creative_recommendations=plan.get("creative_recommendations", []),
                comparisons=plan.get("comparisons", []),
                evidence_refs=plan.get("evidence_refs", []),
                rationale=str(plan.get("rationale", "")),
                validation_passed=bool(validation.get("valid", True)),
                validation_errors=list(validation.get("errors", [])),
                candidates=result.get("candidates", []),
                rejected_candidates=result.get("rejected_candidates", []),
                shared_caps=result.get("shared_caps", []),
                bounded_uncertainty=result.get("bounded_uncertainty", {}),
                experiment_feasibility=result.get("experiment_feasibility", {}),
                ai_usage=ai_usage,
                created_at=now_iso,
            )

            self._adapter.save_decision(decision)
            if ai_usage:
                for entry in ai_usage.get("ledger_entries", []):
                    self._adapter.append_ai_usage(entry)

            flight["decision"] = decision
            return decision, False
        except Exception as exc:
            flight["error"] = exc
            raise
        finally:
            if is_leader:
                with self._inflight_lock:
                    self._inflight_flights.pop(fp, None)
                flight["event"].set()
