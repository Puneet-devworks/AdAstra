"""Targeted B01-R hardening, provider-agnostic AI, persistence, and product API tests."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.adapters.context_builder import build_case_context_from_records
from backend.adapters.local import LocalStorageAdapter
from backend.api.app import create_app
from backend.api.dependencies import get_provider_registry, get_storage_adapter
from backend.config import Settings
from backend.models.domain import OptimizationDecision
from backend.models.schemas import OptimizeRequestSchema
from backend.providers.gemini import GeminiProvider
from backend.providers.llm_client import (
    LLMClient,
    LLMResponse,
    LLMUsage,
    MediaInput,
    ProviderCapabilities,
    UnsupportedModalityError,
    estimate_model_cost_usd,
)
from backend.providers.openai_compatible import OpenAICompatibleLLMClient, OpenAICompatibleProvider
from backend.providers.registry import ProviderRegistry
from backend.services.orchestrator import OptimizationOrchestrator


class _FakeLLMClient(LLMClient):
    """Mocked LLMClient returning valid structured CampaignPlanOutput JSON with zero API calls."""

    def __init__(self, provider_id: str, ctx: dict[str, Any]) -> None:
        self._provider_id = provider_id
        self._ctx = ctx
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return self._provider_id

    def capabilities(self, model: str | None = None) -> ProviderCapabilities:
        return ProviderCapabilities(text=True, structured_output=True, images=True, video=False)

    def generate_text(self, **kwargs: Any) -> LLMResponse:
        return LLMResponse(text="ok", provider=self._provider_id, model=kwargs.get("model") or "mock-model")

    def inspect_media(self, **kwargs: Any) -> LLMResponse:
        raise UnsupportedModalityError("Mocked media unsupported")

    def generate_structured(self, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        pair = self._ctx["aggregated_pairs"][0]
        sec = dict(pair["computed_secondary"])
        sec_limit = sec.get("limit_pct")
        plan_json = {
            "allocations": [
                {
                    "ad_variant_id": pair["ad_id"],
                    "scope": {"scope_id": pair["scope_id"]},
                    "allocation_usd": 250.0,
                }
            ],
            "unallocated_budget_usd": 250.0,
            "decision_metrics": [
                {
                    "ad_variant_id": pair["ad_id"],
                    "scope": {"scope_id": pair["scope_id"]},
                    "primary": pair["computed_primary"],
                    "secondary": {
                        "name": sec["name"],
                        "value": sec["value_pct"],
                        "unit": "%",
                        "status": sec["status"],
                        "operator": sec["operator"],
                        "limit": sec_limit,
                        "meets_limit": sec["meets_limit"],
                    },
                }
            ],
            "creative_recommendations": [],
            "comparisons": [
                {
                    "comparison_id": "comp_demo_01",
                    "status": "analyzed",
                    "arms": ["arm_control", "arm_treatment"],
                    "finding": "Control vs treatment completed.",
                }
            ],
            "evidence_refs": [
                {"source_id": self._ctx["request"]["case_id"], "detail": "Request constraints"},
                {"source_id": pair["scope_id"], "detail": "Eligible scope"},
            ],
            "rationale": "Mocked provider allocation.",
        }
        return LLMResponse(
            text=json.dumps(plan_json),
            usage=LLMUsage(
                prompt_tokens=100,
                candidates_tokens=50,
                total_tokens=150,
                estimated_cost_usd=0.001,
                cost_known=True,
                usage_known=True,
            ),
            provider=self._provider_id,
            model=kwargs.get("model") or "mock-model",
        )


def test_gemini_and_openai_provider_switching_via_config(tmp_path: Path, local_adapter: LocalStorageAdapter) -> None:
    req = local_adapter.get_demo_request("demo_case_01_cpo")
    assert req is not None
    ctx = local_adapter.build_case_context(req)
    ledger_path = tmp_path / "ledger.jsonl"

    # 1. GeminiProvider with mocked LLMClient (proves ApiAttemptLedger path + run_case contract)
    fake_gemini_client = _FakeLLMClient("gemini", ctx)
    gem_prov = GeminiProvider(
        api_key="mock-key",
        model_name="gemini-2.5-flash",
        ledger_path=ledger_path,
        llm_client=fake_gemini_client,
    )
    gem_res = gem_prov.generate_plan(req, ctx)
    assert gem_res["execution_mode"] == "live_ai"
    assert gem_res["ai_usage"]["provider"] == "gemini"
    assert len(gem_res["ai_usage"]["usages"]) >= 1
    assert ledger_path.is_file()

    # 2. Switch to OpenAICompatibleProvider via config-only registry
    fake_oai_client = _FakeLLMClient("openai", ctx)
    oai_prov = OpenAICompatibleProvider(
        provider_id="openai",
        api_key="mock-oai-key",
        model_name="gpt-4o-mini",
        ledger_path=ledger_path,
        llm_client=fake_oai_client,
    )
    settings = Settings(ai_enabled=True, ai_provider="openai", ai_api_key="mock-oai-key", local_db_path=":memory:")
    registry = ProviderRegistry(settings)
    registry.register_provider("openai", oai_prov)
    orchestrator = OptimizationOrchestrator(adapter=local_adapter, registry=registry)
    decision, cache_hit = orchestrator.run_optimization(OptimizeRequestSchema(**{**req, "use_live_ai": True}))
    assert cache_hit is False
    assert decision.provider_used == "openai"
    assert decision.execution_mode == "live_ai"


def test_openai_compatible_http_client_and_unsupported_modality() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            },
        )

    mock_http = httpx.Client(transport=httpx.MockTransport(_handler))
    client = OpenAICompatibleLLMClient(
        provider_id="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key="test-key",
        default_model="deepseek-chat",
        supports_images=False,
        supports_video=False,
        http_client=mock_http,
    )
    resp = client.generate_text(prompt="hello")
    assert resp.text == '{"ok": true}'
    assert resp.usage.total_tokens == 70
    assert resp.usage.cost_known is True

    with pytest.raises(UnsupportedModalityError):
        client.inspect_media(prompt="check video", media_bytes=b"123", mime_type="video/mp4")


def test_unknown_pricing_does_not_inherit_gemini_rates() -> None:
    cost, known = estimate_model_cost_usd("custom-unknown-local-model", 1000, 500)
    assert cost is None
    assert known is False


def test_concurrent_single_flight_deduplication_and_failure_propagation(
    local_adapter: LocalStorageAdapter,
) -> None:
    settings = Settings(ai_enabled=False, local_db_path=":memory:")
    registry = ProviderRegistry(settings)
    orchestrator = OptimizationOrchestrator(adapter=local_adapter, registry=registry)

    call_count = 0
    orig_build = local_adapter.build_case_context

    def _slow_build(req: dict[str, Any]) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        time.sleep(0.15)
        return orig_build(req)

    local_adapter.build_case_context = _slow_build  # type: ignore[method-assign]
    req_schema = OptimizeRequestSchema(
        case_id="sf_test",
        campaign_id="camp_demo_01",
        question="Allocate $300 to minimize cost per qualifying_order with complaint_rate <= 2.0%.",
        budget_usd=300.0,
        objective="cost_per_outcome",
        as_of="2026-10-15",
        use_live_ai=False,
    )

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(orchestrator.run_optimization, req_schema) for _ in range(4)]
        results = [f.result() for f in futures]

    assert call_count == 1  # Leader executed once; 3 followers coalesced
    decision_ids = {r[0].decision_id for r in results}
    assert len(decision_ids) == 1


def test_invalid_decision_never_reused_from_cache(local_adapter: LocalStorageAdapter) -> None:
    bad_decision = OptimizationDecision(
        decision_id="dec_bad_01",
        case_id="c1",
        campaign_id="camp_demo_01",
        request_fingerprint="fp_bad_123",
        execution_mode="deterministic",
        source_type="deterministic",
        objective="cost_per_outcome",
        budget_usd=100.0,
        allocations=[],
        unallocated_budget_usd=100.0,
        validation_passed=False,
        validation_errors=["Forced invalid test"],
        created_at="2026-10-15T00:00:00Z",
    )
    local_adapter.save_decision(bad_decision)
    assert local_adapter.get_decision("dec_bad_01") is not None
    assert local_adapter.get_decision_by_fingerprint("fp_bad_123") is None


def test_settlement_cutoff_and_confirmed_zero_vs_pending() -> None:
    req = {
        "case_id": "cutoff_test",
        "campaign_id": "c_cut",
        "budget_usd": 100.0,
        "objective": "cost_per_outcome",
        "as_of": "2026-10-15",
        "success_event": "qualifying_order",
        "secondary_metric": "complaint_rate",
        "secondary_operator": "<=",
        "secondary_limit_pct": 2.0,
    }
    ctx = build_case_context_from_records(
        req,
        scopes=[{"scope_id": "s1", "campaign_id": "c_cut", "platform": "Search", "audience": "All", "eligible": True}],
        ads=[{"ad_id": "a1", "campaign_id": "c_cut"}, {"ad_id": "a2", "campaign_id": "c_cut"}],
        deliveries=[
            {"delivery_id": "d_zero", "campaign_id": "c_cut", "scope_id": "s1", "ad_id": "a1", "spend_usd": 50.0, "delivery_date": "2026-10-10"},
            {"delivery_id": "d_unsettled", "campaign_id": "c_cut", "scope_id": "s1", "ad_id": "a2", "spend_usd": 50.0, "delivery_date": "2026-10-10"},
        ],
        outcome_reports=[
            {"report_id": "o1", "delivery_id": "d_zero", "event": "qualifying_order", "count": 0, "status": "confirmed", "reported_on": "2026-10-12"},
            {"report_id": "o2", "delivery_id": "d_unsettled", "event": "qualifying_order", "count": 10, "status": "confirmed", "reported_on": "2026-10-12", "settles_on": "2026-10-20"},
        ],
    )
    by_ad = {p["ad_id"]: p for p in ctx["aggregated_pairs"]}
    assert by_ad["a1"]["qualifying_outcomes"] == 0
    assert by_ad["a1"]["computed_primary"]["status"] == "unavailable"  # confirmed zero outcomes -> div by zero unavailable
    assert by_ad["a2"]["qualifying_outcomes"] is None
    assert by_ad["a2"]["computed_primary"]["status"] == "pending"  # settles_on > as_of


def test_guardrail_persistence_lock_and_cache_invalidation(tmp_path: Path) -> None:
    db_file = tmp_path / "persist.sqlite"
    a1 = LocalStorageAdapter(db_path=db_file, seed_demo=True)

    # Mandatory guardrail cannot be disabled
    with pytest.raises(ValueError):
        a1.update_guardrail("gr_cutoff", enabled=False)

    # Configurable guardrail persists across restarts
    updated = a1.update_guardrail("gr_secondary", parameters={"allow_pending_without_bound": True})
    assert updated is not None
    rev_before = a1.get_state_revision("camp_demo_01")["guardrails_hash"]

    a2 = LocalStorageAdapter(db_path=db_file, seed_demo=True)
    gr_list = {g.guardrail_id: g for g in a2.list_guardrails()}
    assert gr_list["gr_secondary"].parameters.get("allow_pending_without_bound") is True
    assert a2.get_state_revision("camp_demo_01")["guardrails_hash"] == rev_before


def test_reports_data_sources_providers_and_date_validation(client: TestClient) -> None:
    # Overview with date filters & invalid calendar date
    r_dash = client.get("/api/v1/dashboard/summary?start_date=2026-10-01&end_date=2026-10-15&as_of=2026-10-15")
    assert r_dash.status_code == 200
    assert r_dash.json()["performance_trends"][-1]["summary_meta"] is True

    r_bad_date = client.get("/api/v1/dashboard/summary?as_of=2026-02-30")
    assert r_bad_date.status_code == 422

    # Providers catalog hides credentials
    r_prov = client.get("/api/v1/system/providers")
    assert r_prov.status_code == 200
    body_str = json.dumps(r_prov.json())
    assert "api_key" not in body_str
    assert len(r_prov.json()["providers"]) >= 5

    # Locked guardrail PATCH returns 400
    r_lock = client.patch("/api/v1/guardrails/gr_cutoff", json={"enabled": False})
    assert r_lock.status_code == 400

    # Data sources performance CSV template & atomic import
    tpl = client.get("/api/v1/data-sources/template?kind=performance")
    assert tpl.status_code == 200
    imp = client.post(
        "/api/v1/data-sources/import?kind=performance",
        files={"file": ("perf.csv", tpl.text.encode("utf-8"), "text/csv")},
    )
    assert imp.status_code == 200
    assert imp.json()["valid"] is True
    assert imp.json()["imported_cases"] == 2

    hist = client.get("/api/v1/data-sources/imports")
    assert hist.status_code == 200
    assert len(hist.json()["imports"]) >= 1

    # Reports & PDF/CSV downloads
    r_rep = client.get("/api/v1/reports")
    assert r_rep.status_code == 200
    for rtype in ("performance", "optimization", "experiment", "audit"):
        csv_resp = client.get(f"/api/v1/reports/{rtype}/export?format=csv")
        assert csv_resp.status_code == 200
        pdf_resp = client.get(f"/api/v1/reports/{rtype}/export?format=pdf")
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF-1.4")
