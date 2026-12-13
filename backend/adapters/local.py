"""Lightweight local persistence adapter backed by SQLite and synthetic demo seed."""

from __future__ import annotations

import hashlib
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


MANDATORY_LOCKED_GUARDRAILS = frozenset({
    "gr_cutoff",
    "gr_creative",
    "gr_shared_cap",
    "gr_indivisible",
    "gr_net_value",
})


class LocalStorageAdapter(StorageAdapter):
    """Thread-safe local adapter using SQLite for decisions, guardrails, observations, imports & evidence."""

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
        self._seed_and_load_persisted_state()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    decision_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    validation_passed INTEGER NOT NULL DEFAULT 1,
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

                CREATE TABLE IF NOT EXISTS guardrails (
                    guardrail_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS creative_observations (
                    observation_id TEXT PRIMARY KEY,
                    ad_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS imported_requests (
                    case_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS imported_evidence (
                    record_key TEXT PRIMARY KEY,
                    record_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS import_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(decisions)").fetchall()}
            if "validation_passed" not in cols:
                self._conn.execute(
                    "ALTER TABLE decisions ADD COLUMN validation_passed INTEGER NOT NULL DEFAULT 1"
                )
            self._conn.commit()

    def _seed_and_load_persisted_state(self) -> None:
        with self._lock:
            # 1. Guardrails: seed defaults if missing, then load all from SQLite
            for g in self._dataset.get("guardrails", []):
                g_copy = dict(g)
                g_copy["locked"] = g_copy["guardrail_id"] in MANDATORY_LOCKED_GUARDRAILS
                existing = self._conn.execute(
                    "SELECT 1 FROM guardrails WHERE guardrail_id = ?", (g_copy["guardrail_id"],)
                ).fetchone()
                if not existing:
                    self._conn.execute(
                        "INSERT INTO guardrails (guardrail_id, payload_json) VALUES (?, ?)",
                        (g_copy["guardrail_id"], json.dumps(g_copy)),
                    )

            # 2. Creative observations: seed defaults if missing
            for o in self._dataset.get("creative_observations", []):
                existing = self._conn.execute(
                    "SELECT 1 FROM creative_observations WHERE observation_id = ?", (o["observation_id"],)
                ).fetchone()
                if not existing:
                    self._conn.execute(
                        "INSERT INTO creative_observations (observation_id, ad_id, payload_json) VALUES (?, ?, ?)",
                        (o["observation_id"], o["ad_id"], json.dumps(o)),
                    )

            # 3. Load persisted imported evidence into in-memory dataset overlay
            ev_rows = self._conn.execute("SELECT record_type, payload_json FROM imported_evidence").fetchall()
            for r in ev_rows:
                self._apply_evidence_record_locked(r["record_type"], json.loads(r["payload_json"]))

            self._conn.commit()

    def _apply_evidence_record_locked(self, record_type: str, payload: dict[str, Any]) -> None:
        table_map = {
            "campaign": ("campaigns", "campaign_id"),
            "scope": ("scopes", "scope_id"),
            "ad": ("ads", "ad_id"),
            "delivery": ("deliveries", "delivery_id"),
            "outcome_report": ("outcome_reports", "report_id"),
            "secondary_report": ("secondary_reports", "report_id"),
        }
        if record_type not in table_map:
            return
        ds_key, id_field = table_map[record_type]
        items: list[dict[str, Any]] = self._dataset[ds_key]
        rec_id = payload.get(id_field)
        for idx, existing in enumerate(items):
            if existing.get(id_field) == rec_id:
                items[idx] = payload
                return
        items.append(payload)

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
        with self._lock:
            rows = self._conn.execute("SELECT payload_json FROM creative_observations").fetchall()
        obs = [CreativeObservation.model_validate_json(r["payload_json"]) for r in rows]
        if ad_id is not None:
            obs = [o for o in obs if o.ad_id == ad_id]
        return obs

    def save_creative_observation(self, obs: CreativeObservation) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO creative_observations (observation_id, ad_id, payload_json) VALUES (?, ?, ?)",
                (obs.observation_id, obs.ad_id, obs.model_dump_json()),
            )
            self._conn.commit()

    def list_guardrails(self) -> list[GuardrailConfig]:
        with self._lock:
            rows = self._conn.execute("SELECT payload_json FROM guardrails ORDER BY guardrail_id").fetchall()
        return [GuardrailConfig.model_validate_json(r["payload_json"]) for r in rows]

    def update_guardrail(
        self,
        guardrail_id: str,
        *,
        enabled: bool | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> GuardrailConfig | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM guardrails WHERE guardrail_id = ?", (guardrail_id,)
            ).fetchone()
            if not row:
                return None
            g = GuardrailConfig.model_validate_json(row["payload_json"])
            if g.locked and enabled is False:
                raise ValueError(f"Mandatory safety guardrail '{guardrail_id}' cannot be disabled.")
            if guardrail_id == "gr_secondary" and parameters and parameters.get("allow_pending_without_bound"):
                raise ValueError("Mandatory secondary eligibility check cannot be bypassed via 'allow_pending_without_bound'.")
            updated = g.model_copy(
                update={
                    "enabled": enabled if enabled is not None else g.enabled,
                    "parameters": {**g.parameters, **(parameters or {})},
                }
            )
            self._conn.execute(
                "UPDATE guardrails SET payload_json = ? WHERE guardrail_id = ?",
                (updated.model_dump_json(), guardrail_id),
            )
            self._conn.commit()
            return updated

    def list_demo_requests(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT payload_json FROM imported_requests").fetchall()
        imported = [json.loads(r["payload_json"]) for r in rows]
        return [dict(r) for r in self._dataset["demo_requests"]] + imported

    def get_demo_request(self, case_id: str) -> dict[str, Any] | None:
        for r in self.list_demo_requests():
            if r["case_id"] == case_id:
                return dict(r)
        return None

    def save_imported_requests(self, rows: list[dict[str, Any]]) -> int:
        with self._lock:
            added = 0
            for r in rows:
                cid = str(r["case_id"])
                self._conn.execute(
                    "INSERT OR REPLACE INTO imported_requests (case_id, payload_json) VALUES (?, ?)",
                    (cid, json.dumps(r)),
                )
                added += 1
            self._conn.commit()
            return added

    def save_imported_evidence(self, records: list[dict[str, Any]]) -> int:
        """Atomically persist campaign/scope/ad/delivery/outcome/secondary evidence records."""
        with self._lock:
            snapshot = {
                k: [dict(item) for item in self._dataset[k]]
                for k in ("campaigns", "scopes", "ads", "deliveries", "outcome_reports", "secondary_reports")
            }
            try:
                count = 0
                for rec in records:
                    rtype = str(rec["record_type"])
                    rkey = f"{rtype}:{rec['record_id']}"
                    payload = rec["payload"]
                    self._conn.execute(
                        "INSERT OR REPLACE INTO imported_evidence (record_key, record_type, payload_json) VALUES (?, ?, ?)",
                        (rkey, rtype, json.dumps(payload)),
                    )
                    self._apply_evidence_record_locked(rtype, payload)
                    count += 1
                self._conn.commit()
                return count
            except Exception:
                self._conn.rollback()
                for k, orig in snapshot.items():
                    self._dataset[k] = orig
                raise

    def record_import_history(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO import_history (payload_json, created_at) VALUES (?, ?)",
                (json.dumps(entry), str(entry.get("created_at", ""))),
            )
            self._conn.commit()

    def list_import_history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM import_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def get_state_revision(self, campaign_id: str) -> dict[str, str]:
        guardrails = [g.model_dump() for g in self.list_guardrails()]
        observations = [o.model_dump() for o in self.list_creative_observations()]
        ev_payload = {
            "campaign": [c for c in self._dataset["campaigns"] if c.get("campaign_id") == campaign_id],
            "scopes": [s for s in self._dataset["scopes"] if s.get("campaign_id") == campaign_id],
            "ads": [a for a in self._dataset["ads"] if a.get("campaign_id") == campaign_id],
            "deliveries": [d for d in self._dataset["deliveries"] if d.get("campaign_id") == campaign_id],
            "ad_limits": self._dataset["ad_limits"],
            "outcome_reports": self._dataset["outcome_reports"],
            "secondary_reports": self._dataset["secondary_reports"],
            "video_segments": self._dataset["video_segments"],
            "ab_tests": self._dataset["ab_tests"],
        }
        return {
            "guardrails_hash": hashlib.sha256(json.dumps(guardrails, sort_keys=True).encode()).hexdigest()[:12],
            "observations_hash": hashlib.sha256(json.dumps(observations, sort_keys=True).encode()).hexdigest()[:12],
            "evidence_hash": hashlib.sha256(json.dumps(ev_payload, sort_keys=True).encode()).hexdigest()[:12],
        }

    def build_case_context(self, request: dict[str, Any]) -> dict[str, Any]:
        cid = str(request["campaign_id"])
        camp = self.get_campaign(cid)
        brief = {
            "campaign_id": cid,
            "file": f"{cid}.md",
            "title": camp.title if camp else cid,
            "content": camp.brief_content if camp else "",
        }
        observations = self.list_creative_observations()
        obs_by_sha = {o.sha256: o.observation_text for o in observations}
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
                INSERT OR REPLACE INTO decisions
                (decision_id, case_id, request_fingerprint, validation_passed, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.decision_id,
                    decision.case_id,
                    decision.request_fingerprint,
                    1 if decision.validation_passed else 0,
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
                """
                SELECT payload_json FROM decisions
                WHERE request_fingerprint = ? AND validation_passed = 1
                ORDER BY created_at DESC LIMIT 1
                """,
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
