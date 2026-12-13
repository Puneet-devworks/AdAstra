"""Lightweight local persistence adapter backed by SQLite and synthetic demo seed."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.adapters.context_builder import build_case_context_from_records
from backend.models.domain import (
    ABComparison,
    AdVariant,
    Campaign,
    CreativeObservation,
    DeliveryScope,
    GuardrailConfig,
    OptimizationDecision,
)
from demo.synthetic_data import build_synthetic_dataset


class LocalStorageAdapter(StorageAdapter):
    """Thread-safe local adapter using SQLite for decisions/usage/imports and synthetic demo fixtures."""

    def __init__(self, db_path: str | Path = ":memory:", seed_demo: bool = True) -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

        self._dataset: dict[str, Any] = (
            build_synthetic_dataset()
            if seed_demo
            else {
                "campaigns": [],
                "scopes": [],
                "ads": [],
                "deliveries": [],
                "ad_limits": [],
                "outcome_reports": [],
                "secondary_reports": [],
                "video_segments": [],
                "ab_tests": [],
                "creative_observations": [],
                "demo_requests": [],
                "guardrails": [],
            }
        )
        self._imported_requests: list[dict[str, Any]] = []
        self._guardrails: dict[str, GuardrailConfig] = {
            g["guardrail_id"]: GuardrailConfig(**g) for g in self._dataset["guardrails"]
        }
        self._observations: dict[str, CreativeObservation] = {
            o["observation_id"]: CreativeObservation(**o)
            for o in self._dataset["creative_observations"]
        }

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    decision_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_decisions_fp ON decisions(request_fingerprint);

                CREATE TABLE IF NOT EXISTS ai_usage_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    attempt_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def health_check(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def list_campaigns(self) -> list[Campaign]:
        return [Campaign(**c) for c in self._dataset["campaigns"]]

    def get_campaign(self, campaign_id: str) -> Campaign | None:
        for c in self._dataset["campaigns"]:
            if c["campaign_id"] == campaign_id:
                return Campaign(**c)
        return None

    def list_scopes(self, campaign_id: str | None = None) -> list[DeliveryScope]:
        rows = self._dataset["scopes"]
        if campaign_id is not None:
            rows = [r for r in rows if r["campaign_id"] == campaign_id]
        return [DeliveryScope(**r) for r in rows]

    def list_ads(self, campaign_id: str | None = None) -> list[AdVariant]:
        rows = self._dataset["ads"]
        if campaign_id is not None:
            rows = [r for r in rows if r["campaign_id"] == campaign_id]
        return [AdVariant(**r) for r in rows]

    def list_deliveries(self, campaign_id: str | None = None) -> list[dict[str, Any]]:
        rows = self._dataset["deliveries"]
        if campaign_id is not None:
            rows = [r for r in rows if r["campaign_id"] == campaign_id]
        return [dict(r) for r in rows]

    def list_ab_comparisons(self, campaign_id: str | None = None) -> list[ABComparison]:
        seen_cids: list[str] = []
        target_campaigns = (
            [c["campaign_id"] for c in self._dataset["campaigns"] if c["campaign_id"] == campaign_id]
            if campaign_id
            else [c["campaign_id"] for c in self._dataset["campaigns"]]
        )
        results: list[ABComparison] = []
        for cid in target_campaigns:
            camp = self.get_campaign(cid)
            if not camp:
                continue
            ctx = self.build_case_context({
                "case_id": f"ab_view_{cid}",
                "campaign_id": cid,
                "question": "",
                "budget_usd": 100.0,
                "objective": camp.objective,
                "as_of": "2099-12-31",
                "success_event": camp.success_event,
                "secondary_metric": camp.secondary_metric,
                "secondary_operator": camp.secondary_operator,
                "secondary_limit_pct": camp.secondary_limit_pct,
            })
            for comp_id, comp in ctx.get("reconstructed_ab_tests", {}).items():
                if comp_id in seen_cids:
                    continue
                seen_cids.append(comp_id)
                results.append(ABComparison(comparison_id=comp_id, campaign_id=cid, arms=comp["arms"]))
        return results

    def list_creative_observations(self, ad_id: str | None = None) -> list[CreativeObservation]:
        obs = list(self._observations.values())
        if ad_id is not None:
            obs = [o for o in obs if o.ad_id == ad_id]
        return obs

    def save_creative_observation(self, obs: CreativeObservation) -> None:
        with self._lock:
            self._observations[obs.observation_id] = obs

    def list_guardrails(self) -> list[GuardrailConfig]:
        return list(self._guardrails.values())

    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> GuardrailConfig | None:
        with self._lock:
            g = self._guardrails.get(guardrail_id)
            if g is None:
                return None
            updated = g.model_copy(
                update={
                    "enabled": enabled if enabled is not None else g.enabled,
                    "parameters": {**g.parameters, **(parameters or {})},
                }
            )
            self._guardrails[guardrail_id] = updated
            return updated

    def list_demo_requests(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._dataset["demo_requests"]] + [dict(r) for r in self._imported_requests]

    def get_demo_request(self, case_id: str) -> dict[str, Any] | None:
        for r in self.list_demo_requests():
            if r["case_id"] == case_id:
                return dict(r)
        return None

    def save_imported_requests(self, rows: list[dict[str, Any]]) -> int:
        with self._lock:
            existing_ids = {r["case_id"] for r in self._imported_requests}
            added = 0
            for r in rows:
                cid = str(r["case_id"])
                if cid not in existing_ids:
                    self._imported_requests.append(dict(r))
                    existing_ids.add(cid)
                    added += 1
            return added

    def build_case_context(self, request: dict[str, Any]) -> dict[str, Any]:
        cid = str(request["campaign_id"])
        camp = self.get_campaign(cid)
        brief = {
            "campaign_id": cid,
            "file": f"{cid}.md",
            "title": camp.title if camp else cid,
            "content": camp.brief_content if camp else "",
        }
        obs_by_sha = {o.sha256: o.observation_text for o in self._observations.values()}
        return build_case_context_from_records(
            request,
            campaign_brief=brief,
            scopes=self._dataset["scopes"],
            ads=self._dataset["ads"],
            deliveries=self._dataset["deliveries"],
            ad_limits=self._dataset["ad_limits"],
            outcome_reports=self._dataset["outcome_reports"],
            secondary_reports=self._dataset["secondary_reports"],
            video_segments=self._dataset["video_segments"],
            ab_tests=self._dataset["ab_tests"],
            media_observations_by_sha=obs_by_sha,
        )

    def save_decision(self, decision: OptimizationDecision) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO decisions (decision_id, case_id, request_fingerprint, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    decision.decision_id,
                    decision.case_id,
                    decision.request_fingerprint,
                    decision.model_dump_json(),
                    decision.created_at,
                ),
            )
            self._conn.commit()

    def get_decision(self, decision_id: str) -> OptimizationDecision | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM decisions WHERE decision_id = ?",
                (decision_id,),
            ).fetchone()
        if not row:
            return None
        return OptimizationDecision.model_validate_json(row["payload_json"])

    def get_decision_by_fingerprint(self, fingerprint: str) -> OptimizationDecision | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM decisions WHERE request_fingerprint = ? ORDER BY created_at DESC LIMIT 1",
                (fingerprint,),
            ).fetchone()
        if not row:
            return None
        return OptimizationDecision.model_validate_json(row["payload_json"])

    def list_decisions(self, limit: int = 50) -> list[OptimizationDecision]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM decisions ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [OptimizationDecision.model_validate_json(r["payload_json"]) for r in rows]

    def append_ai_usage(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO ai_usage_ledger (attempt_id, payload_json, created_at) VALUES (?, ?, ?)",
                (
                    str(entry.get("attempt_id", "")),
                    json.dumps(entry, ensure_ascii=False),
                    str(entry.get("timestamp_utc", "")),
                ),
            )
            self._conn.commit()

    def list_ai_usage(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM ai_usage_ledger ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]


_DEFAULT_ADAPTER: LocalStorageAdapter | None = None


def get_default_adapter() -> LocalStorageAdapter:
    global _DEFAULT_ADAPTER
    if _DEFAULT_ADAPTER is None:
        from backend.config import get_settings

        settings = get_settings()
        _DEFAULT_ADAPTER = LocalStorageAdapter(
            db_path=settings.local_db_path,
            seed_demo=(settings.execution_mode == "demo"),
        )
    return _DEFAULT_ADAPTER
