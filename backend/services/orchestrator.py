"""Optimization orchestration service with application-scoped single-flight and rich cache keys."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
import time
import uuid
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.engine.agent import SYSTEM_INSTRUCTION
from backend.engine.tools import INSPECTION_PROMPT_VERSION
from backend.models.domain import AllocationItem, DEMO_WORKSPACE_ID, OptimizationDecision
from backend.models.schemas import OptimizeRequestSchema
from backend.providers.gateway import AIGateway
from backend.providers.registry import ProviderRegistry


ENGINE_REVISION = "adastra-engine-v1.2"
PLANNING_PROMPT_REVISION = hashlib.sha256(SYSTEM_INSTRUCTION.encode("utf-8")).hexdigest()[:12]


class OptimizationOrchestrator:
    """Coordinates deterministic and provider-agnostic live AI optimization."""

    def __init__(
        self,
        adapter: StorageAdapter,
        registry: ProviderRegistry,
        gateway: AIGateway | None = None,
    ) -> None:
        self._adapter = adapter
        self._registry = registry
        self._gateway = gateway or AIGateway(adapter=adapter, settings=registry._settings)
        self._inflight_lock = threading.Lock()
        self._inflight_flights: dict[tuple[str, str], dict[str, Any]] = {}

    def compute_fingerprint(
        self,
        req_dict: dict[str, Any],
        *,
        workspace_id: str = DEMO_WORKSPACE_ID,
        use_live_ai: bool,
        provider_id: str,
        model_name: str,
        fallback_model: str | None,
        base_url: str | None,
        state_rev: dict[str, str],
    ) -> str:
        payload = json.dumps(
            {
                "workspace_id": workspace_id,
                "engine_revision": ENGINE_REVISION,
                "inspection_prompt_version": INSPECTION_PROMPT_VERSION,
                "planning_prompt_revision": PLANNING_PROMPT_REVISION,
                "use_live_ai": use_live_ai,
                "provider_id": provider_id,
                "model_name": model_name,
                "fallback_model": fallback_model,
                "base_url": base_url,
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

    def run_optimization(
        self,
        payload: OptimizeRequestSchema,
        *,
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> tuple[OptimizationDecision, bool]:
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
            fallback_model = getattr(provider, "_fallback_model", None)
            base_url = getattr(provider, "_base_url", None)
        else:
            provider = self._registry.get_deterministic_provider()
            use_live = False
            provider_id = provider.provider_name
            model_name = "adastra-deterministic-v1"
            fallback_model = None
            base_url = None

        req_dict = payload.model_dump()
        req_dict["case_id"] = payload.case_id or f"adhoc_{uuid.uuid4().hex[:8]}"
        state_rev = self._adapter.get_state_revision(req_dict["campaign_id"], workspace_id=workspace_id)
        fp = self.compute_fingerprint(
            req_dict,
            workspace_id=workspace_id,
            use_live_ai=use_live,
            provider_id=provider_id,
            model_name=model_name,
            fallback_model=fallback_model,
            base_url=base_url,
            state_rev=state_rev,
        )

        flight_key = (workspace_id, fp)

        # Single-flight coordination with in-lock cache check (prevents TOCTOU race)
        is_leader = False
        with self._inflight_lock:
            cached = self._adapter.get_decision_by_fingerprint(fp, workspace_id=workspace_id)
            if cached is not None and cached.validation_passed:
                return cached, True
            flight = self._inflight_flights.get(flight_key)
            if flight is None:
                flight = {"event": threading.Event(), "error": None, "decision": None}
                self._inflight_flights[flight_key] = flight
                is_leader = True

        if not is_leader:
            if not flight["event"].wait(timeout=60.0):
                raise TimeoutError("Timed out waiting for concurrent optimization request.")
            if flight["error"] is not None:
                raise flight["error"]
            if flight["decision"] is not None:
                return flight["decision"], True
            cached = self._adapter.get_decision_by_fingerprint(fp, workspace_id=workspace_id)
            if cached is not None and cached.validation_passed:
                return cached, True
            raise RuntimeError("Concurrent optimization finished without producing a decision.")

        owner_id = f"worker_{uuid.uuid4().hex[:12]}"
        durable_leader = False
        fence_token: int | None = None
        stop_heartbeat = threading.Event()
        cancel_event = threading.Event()
        heartbeat_thread: threading.Thread | None = None
        try:
            lock_res = self._adapter.acquire_inflight_lock(
                workspace_id=workspace_id,
                fingerprint=fp,
                owner_id=owner_id,
                ttl_seconds=60,
            )
            if lock_res.get("acquired"):
                fence_token = int(lock_res.get("fence_token", 1))
                cached_now = self._adapter.get_decision_by_fingerprint(fp, workspace_id=workspace_id)
                if cached_now is not None and cached_now.validation_passed:
                    self._adapter.complete_inflight_lock(
                        workspace_id=workspace_id,
                        fingerprint=fp,
                        owner_id=owner_id,
                        fence_token=fence_token,
                        status="completed",
                        decision_id=cached_now.decision_id,
                    )
                    flight["decision"] = cached_now
                    return cached_now, True
                durable_leader = True
            else:
                # Another replica holds the durable lock; wait for it to complete or expire.
                deadline = time.monotonic() + 60.0
                while time.monotonic() < deadline:
                    cached = self._adapter.get_decision_by_fingerprint(fp, workspace_id=workspace_id)
                    if cached is not None and cached.validation_passed:
                        flight["decision"] = cached
                        return cached, True
                    time.sleep(0.05)
                    recheck = self._adapter.acquire_inflight_lock(
                        workspace_id=workspace_id,
                        fingerprint=fp,
                        owner_id=owner_id,
                        ttl_seconds=60,
                    )
                    if recheck.get("acquired"):
                        fence_token = int(recheck.get("fence_token", 1))
                        cached_after = self._adapter.get_decision_by_fingerprint(fp, workspace_id=workspace_id)
                        if cached_after is not None and cached_after.validation_passed:
                            self._adapter.complete_inflight_lock(
                                workspace_id=workspace_id,
                                fingerprint=fp,
                                owner_id=owner_id,
                                fence_token=fence_token,
                                status="completed",
                                decision_id=cached_after.decision_id,
                            )
                            flight["decision"] = cached_after
                            return cached_after, True
                        if recheck.get("status") == "failed" and recheck.get("error_message"):
                            self._adapter.complete_inflight_lock(
                                workspace_id=workspace_id,
                                fingerprint=fp,
                                owner_id=owner_id,
                                fence_token=fence_token,
                                status="failed",
                                error_message=str(recheck.get("error_message")),
                            )
                            raise RuntimeError(str(recheck.get("error_message")))
                        durable_leader = True
                        break
                if not durable_leader:
                    raise TimeoutError("Timed out waiting for remote replica optimization request.")

            if durable_leader and fence_token is not None:
                def _lease_heartbeat() -> None:
                    while not stop_heartbeat.wait(20.0):
                        ok = self._adapter.renew_inflight_lock(
                            workspace_id=workspace_id,
                            fingerprint=fp,
                            owner_id=owner_id,
                            fence_token=fence_token,
                            ttl_seconds=60,
                        )
                        if not ok:
                            cancel_event.set()
                            return

                heartbeat_thread = threading.Thread(target=_lease_heartbeat, daemon=True)
                heartbeat_thread.start()

            ctx = self._adapter.build_case_context(req_dict, workspace_id=workspace_id)
            guardrails = self._adapter.list_guardrails(workspace_id=workspace_id)
            if use_live:
                fallback_pid = self._registry._settings.ai_fallback_provider if hasattr(self._registry._settings, "ai_fallback_provider") else None
                fb_prov = self._registry.build_live_provider(fallback_pid) if fallback_pid else None
                result = self._gateway.execute_live_plan(
                    workspace_id=workspace_id,
                    request_id=f"{req_dict['case_id']}:{fp}",
                    primary_provider=provider,
                    fallback_provider=fb_prov,
                    request=req_dict,
                    ctx=ctx,
                    cancel_event=cancel_event,
                )
            else:
                result = provider.generate_plan(req_dict, ctx, guardrails=guardrails)

            plan = result["plan"]
            validation = result["validation"]
            now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
            ai_usage = result.get("ai_usage")

            raw_dm = plan.get("decision_metrics", {})
            norm_dm = raw_dm if isinstance(raw_dm, dict) else {"pair_metrics": raw_dm}

            validation_passed = bool(validation.get("valid", True))
            val_errors = list(validation.get("errors", []))
            raw_allocs = [AllocationItem(**a) for a in plan.get("allocations", [])]
            # Reject invalid plans as actionable recommendations
            effective_allocs = raw_allocs if validation_passed else []
            effective_unalloc = (
                float(plan.get("unallocated_budget_usd", 0.0))
                if validation_passed
                else float(req_dict["budget_usd"])
            )
            rationale_txt = str(plan.get("rationale", ""))
            if not validation_passed:
                rationale_txt = f"REJECTED (validation failed): {'; '.join(val_errors)}"

            decision = OptimizationDecision(
                decision_id=f"dec_{uuid.uuid4().hex[:12]}",
                workspace_id=workspace_id,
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
                allocations=effective_allocs,
                unallocated_budget_usd=effective_unalloc,
                projected_outcomes=result.get("projected_outcomes") if validation_passed else None,
                projected_net_value_usd=result.get("projected_net_value_usd") if validation_passed else None,
                decision_metrics=norm_dm,
                creative_recommendations=plan.get("creative_recommendations", []),
                comparisons=plan.get("comparisons", []),
                evidence_refs=plan.get("evidence_refs", []),
                rationale=rationale_txt,
                validation_passed=validation_passed,
                validation_errors=val_errors,
                candidates=result.get("candidates", []),
                rejected_candidates=result.get("rejected_candidates", []),
                shared_caps=result.get("shared_caps", []),
                bounded_uncertainty=result.get("bounded_uncertainty", {}),
                experiment_feasibility=result.get("experiment_feasibility", {}),
                ai_usage=ai_usage,
                created_at=now_iso,
            )

            if durable_leader and fence_token is not None:
                saved = self._adapter.save_decision_fenced(
                    decision,
                    workspace_id=workspace_id,
                    fingerprint=fp,
                    owner_id=owner_id,
                    fence_token=fence_token,
                )
                if not saved:
                    # Fenced out by a newer lease holder; return newer decision if available
                    cached_newer = self._adapter.get_decision_by_fingerprint(fp, workspace_id=workspace_id)
                    if cached_newer is not None and cached_newer.validation_passed:
                        flight["decision"] = cached_newer
                        return cached_newer, True
                    raise RuntimeError("Lease lost before decision commit (fenced out).")
            else:
                self._adapter.save_decision(decision, workspace_id=workspace_id)

            if ai_usage:
                for entry in ai_usage.get("ledger_entries", []):
                    self._adapter.append_ai_usage(entry, workspace_id=workspace_id)

            flight["decision"] = decision
            return decision, False
        except Exception as exc:
            if durable_leader:
                self._adapter.complete_inflight_lock(
                    workspace_id=workspace_id,
                    fingerprint=fp,
                    owner_id=owner_id,
                    fence_token=fence_token,
                    status="failed",
                    error_message=str(exc)[:500],
                )
            flight["error"] = exc
            raise
        finally:
            stop_heartbeat.set()
            if heartbeat_thread is not None:
                heartbeat_thread.join(timeout=1.0)
            if is_leader:
                with self._inflight_lock:
                    self._inflight_flights.pop(flight_key, None)
                flight["event"].set()
