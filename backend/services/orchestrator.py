"""Optimization orchestration service with content-hash caching and single-flight."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
import uuid
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.models.domain import AllocationItem, OptimizationDecision
from backend.models.schemas import OptimizeRequestSchema
from backend.providers.deterministic import DeterministicProvider
from backend.providers.gemini import GeminiProvider


class OptimizationOrchestrator:
    """Coordinates deterministic and optional live Gemini optimization with caching & single-flight."""

    def __init__(
        self,
        adapter: StorageAdapter,
        *,
        deterministic_provider: DeterministicProvider | None = None,
        gemini_provider: GeminiProvider | None = None,
    ) -> None:
        self._adapter = adapter
        self._deterministic = deterministic_provider or DeterministicProvider()
        self._gemini = gemini_provider
        self._inflight_lock = threading.Lock()
        self._inflight_events: dict[str, threading.Event] = {}

    @staticmethod
    def compute_fingerprint(req_dict: dict[str, Any], use_live_ai: bool) -> str:
        payload = json.dumps(
            {
                "version": "adastra-v1",
                "use_live_ai": use_live_ai,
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
        """Execute optimization with single-flight deduplication and content-hash caching."""
        use_live = bool(payload.use_live_ai and self._gemini and self._gemini.is_configured())
        if payload.use_live_ai and not use_live:
            raise ValueError(
                "Live AI inference requested, but GEMINI_API_KEY is not configured on the server."
            )

        req_dict = payload.model_dump()
        req_dict["case_id"] = payload.case_id or f"adhoc_{uuid.uuid4().hex[:8]}"
        fp = self.compute_fingerprint(req_dict, use_live)

        # Fast-path cache check
        cached = self._adapter.get_decision_by_fingerprint(fp)
        if cached is not None:
            return cached, True

        # Single-flight coordination
        is_leader = False
        with self._inflight_lock:
            ev = self._inflight_events.get(fp)
            if ev is None:
                ev = threading.Event()
                self._inflight_events[fp] = ev
                is_leader = True

        if not is_leader:
            ev.wait(timeout=60.0)
            cached = self._adapter.get_decision_by_fingerprint(fp)
            if cached is not None:
                return cached, True

        try:
            ctx = self._adapter.build_case_context(req_dict)
            provider = self._gemini if use_live and self._gemini else self._deterministic
            result = provider.generate_plan(req_dict, ctx)

            plan = result["plan"]
            validation = result["validation"]
            now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

            decision = OptimizationDecision(
                decision_id=f"dec_{uuid.uuid4().hex[:12]}",
                case_id=req_dict["case_id"],
                campaign_id=req_dict["campaign_id"],
                request_fingerprint=fp,
                execution_mode=result["execution_mode"],
                source_type=result["source_type"],
                objective=req_dict["objective"],
                budget_usd=float(req_dict["budget_usd"]),
                allocations=[AllocationItem(**a) for a in plan.get("allocations", [])],
                unallocated_budget_usd=float(plan.get("unallocated_budget_usd", 0.0)),
                decision_metrics=plan.get("decision_metrics", {}),
                creative_recommendations=plan.get("creative_recommendations", []),
                comparisons=plan.get("comparisons", []),
                evidence_refs=plan.get("evidence_refs", []),
                rationale=str(plan.get("rationale", "")),
                validation_passed=bool(validation.get("valid", True)),
                validation_errors=list(validation.get("errors", [])),
                candidates=result.get("candidates", []),
                shared_caps=result.get("shared_caps", []),
                bounded_uncertainty=result.get("bounded_uncertainty", {}),
                experiment_feasibility=result.get("experiment_feasibility", {}),
                ai_usage=result.get("ai_usage"),
                created_at=now_iso,
            )

            self._adapter.save_decision(decision)
            if result.get("ai_usage"):
                for entry in result["ai_usage"].get("ledger_entries", []):
                    self._adapter.append_ai_usage(entry)

            return decision, False
        finally:
            if is_leader:
                with self._inflight_lock:
                    done_ev = self._inflight_events.pop(fp, None)
                    if done_ev is not None:
                        done_ev.set()
