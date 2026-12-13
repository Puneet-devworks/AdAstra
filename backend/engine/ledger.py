"""Thread-safe, append-only API attempt ledger with lineage and start/completion tracking."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from backend.engine.governor import estimate_usage_cost


def compute_lineage_id(
    manifest_sha256: str,
    model_name: str,
    fallback_model: str | None = None,
    thinking_budget: int = 1024,
    max_output_tokens: int = 4096,
) -> str:
    """Compute execution-lineage identifier tied to manifest and model configuration."""
    payload = json.dumps(
        {
            "manifest_sha256": manifest_sha256,
            "model": model_name,
            "fallback_model": fallback_model,
            "thinking_budget": thinking_budget,
            "max_output_tokens": max_output_tokens,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class ApiAttemptLedger:
    """Append-only JSONL ledger recording attempt-start and attempt-completion transitions."""

    def __init__(self, path: Path, run_id: str | None = None, lineage_id: str | None = None) -> None:
        self.path = path
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.lineage_id = lineage_id or "default"
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _append(self, entry: dict[str, Any]) -> dict[str, Any]:
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._lock:
            with self.path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
        return entry

    def record_start(
        self,
        *,
        case_id: str,
        provider: str = "google_gemini",
        model: str,
        operation_type: str,
        attempt_number: int,
        reserved_tokens: int,
        reserved_cost_usd: float,
        retry_of_attempt_id: str | None = None,
        attempt_id: str | None = None,
    ) -> str:
        """Persist attempt-start event before dispatching API call."""
        aid = attempt_id or uuid.uuid4().hex
        self._append({
            "event_type": "started",
            "attempt_id": aid,
            "run_id": self.run_id,
            "lineage_id": self.lineage_id,
            "case_id": case_id,
            "provider": provider,
            "model": model,
            "model_version": None,
            "operation_type": operation_type,
            "attempt_number": attempt_number,
            "final_status": "unresolved",
            "prompt_tokens": None,
            "output_tokens": None,
            "thinking_tokens": None,
            "cached_tokens": None,
            "total_tokens": None,
            "estimated_cost_usd": None,
            "reserved_tokens": reserved_tokens,
            "reserved_cost_usd": round(reserved_cost_usd, 6),
            "usage_status": "unknown",
            "error_category": None,
            "retry_of_attempt_id": retry_of_attempt_id,
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        })
        return aid

    def record_attempt(
        self,
        *,
        case_id: str,
        provider: str = "google_gemini",
        model: str,
        operation_type: str,
        attempt_number: int,
        final_status: str,
        usage: dict[str, Any] | None,
        reserved_tokens: int,
        reserved_cost_usd: float,
        error_category: str | None = None,
        retry_of_attempt_id: str | None = None,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist terminal attempt-completion event."""
        aid = attempt_id or uuid.uuid4().hex
        if usage and usage.get("total_tokens") is not None:
            usage_status = "known"
            p_tok = usage.get("prompt_tokens")
            o_tok = usage.get("output_tokens")
            t_tok = usage.get("thinking_tokens")
            c_tok = usage.get("cached_tokens")
            tot_tok = usage.get("total_tokens")
            est_cost = estimate_usage_cost(usage)
        else:
            usage_status = "unknown"
            p_tok = None
            o_tok = None
            t_tok = None
            c_tok = None
            tot_tok = None
            est_cost = None

        return self._append({
            "event_type": "completed",
            "attempt_id": aid,
            "run_id": self.run_id,
            "lineage_id": self.lineage_id,
            "case_id": case_id,
            "provider": provider,
            "model": model,
            "model_version": usage.get("model_version") if usage else None,
            "operation_type": operation_type,
            "attempt_number": attempt_number,
            "final_status": final_status,
            "prompt_tokens": p_tok,
            "output_tokens": o_tok,
            "thinking_tokens": t_tok,
            "cached_tokens": c_tok,
            "total_tokens": tot_tok,
            "estimated_cost_usd": round(est_cost, 6) if est_cost is not None else None,
            "reserved_tokens": reserved_tokens,
            "reserved_cost_usd": round(reserved_cost_usd, 6),
            "usage_status": usage_status,
            "error_category": error_category,
            "retry_of_attempt_id": retry_of_attempt_id,
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        })

    def load_entries(self) -> list[dict[str, Any]]:
        """Load deduplicated attempts by (attempt_id, event_type), merging started->completed."""
        if not self.path.is_file():
            return []
        seen_transitions: set[tuple[str, str]] = set()
        merged: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        with self._lock:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                aid = obj.get("attempt_id")
                ev = obj.get("event_type") or "completed"
                if not aid or (aid, ev) in seen_transitions:
                    continue
                seen_transitions.add((aid, ev))
                if aid not in merged:
                    order.append(aid)
                    merged[aid] = obj
                elif ev == "completed":
                    # Terminal event supersedes started event
                    merged[aid] = obj
        return [merged[aid] for aid in order]


def _aggregate_entries(entries: list[dict[str, Any]]) -> dict[str, Any]:
    by_model: dict[str, dict[str, Any]] = {}
    for e in entries:
        m = e.get("model") or "unknown"
        agg = by_model.setdefault(
            m,
            {
                "provider": e.get("provider", "google_gemini"),
                "calls": 0,
                "succeeded": 0,
                "failed": 0,
                "unresolved": 0,
                "unknown_usage": 0,
                "prompt": 0,
                "output": 0,
                "thinking": 0,
                "cached": 0,
                "total": 0,
                "cost_usd": 0.0,
                "unknown_reserved_tokens": 0,
                "unknown_reserved_cost_usd": 0.0,
            },
        )
        agg["calls"] += 1
        st = e.get("final_status")
        if st == "success":
            agg["succeeded"] += 1
        elif st == "unresolved":
            agg["unresolved"] += 1
        else:
            agg["failed"] += 1
        if e.get("usage_status") == "unknown" or e.get("total_tokens") is None:
            agg["unknown_usage"] += 1
            agg["unknown_reserved_tokens"] += int(e.get("reserved_tokens") or 0)
            agg["unknown_reserved_cost_usd"] += float(e.get("reserved_cost_usd") or 0.0)
        else:
            agg["prompt"] += int(e.get("prompt_tokens") or 0)
            agg["output"] += int(e.get("output_tokens") or 0)
            agg["thinking"] += int(e.get("thinking_tokens") or 0)
            agg["cached"] += int(e.get("cached_tokens") or 0)
            agg["total"] += int(e.get("total_tokens") or 0)
            if e.get("estimated_cost_usd") is not None:
                agg["cost_usd"] += float(e.get("estimated_cost_usd") or 0.0)
            else:
                agg["unknown_reserved_cost_usd"] += float(e.get("reserved_cost_usd") or 0.0)

    return {
        "by_model": by_model,
        "calls": sum(v["calls"] for v in by_model.values()),
        "succeeded": sum(v["succeeded"] for v in by_model.values()),
        "failed": sum(v["failed"] for v in by_model.values()),
        "unresolved": sum(v["unresolved"] for v in by_model.values()),
        "unknown_usage": sum(v["unknown_usage"] for v in by_model.values()),
        "prompt": sum(v["prompt"] for v in by_model.values()),
        "output": sum(v["output"] for v in by_model.values()),
        "thinking": sum(v["thinking"] for v in by_model.values()),
        "cached": sum(v["cached"] for v in by_model.values()),
        "total": sum(v["total"] for v in by_model.values()),
        "cost_usd": sum(v["cost_usd"] for v in by_model.values()),
        "unknown_reserved_tokens": sum(v["unknown_reserved_tokens"] for v in by_model.values()),
        "unknown_reserved_cost_usd": sum(v["unknown_reserved_cost_usd"] for v in by_model.values()),
    }


def summarize_ledger_for_governor(path: Path) -> dict[str, Any]:
    """Restore cumulative governance totals from persisted JSONL ledger across restarts."""
    if not path.is_file():
        return {
            "prior_calls": 0,
            "prior_tokens": 0,
            "prior_cost_usd": 0.0,
            "prior_unknown_tokens": 0,
            "prior_unknown_cost_usd": 0.0,
        }
    entries = ApiAttemptLedger(path=path).load_entries()
    agg = _aggregate_entries(entries)
    return {
        "prior_calls": int(agg["calls"]),
        "prior_tokens": int(agg["total"]),
        "prior_cost_usd": float(agg["cost_usd"]),
        "prior_unknown_tokens": int(agg["unknown_reserved_tokens"]),
        "prior_unknown_cost_usd": float(agg["unknown_reserved_cost_usd"]),
    }


def generate_usage_report_from_ledger(
    ledger: ApiAttemptLedger,
    report_path: Path,
    *,
    num_requests_completed: int,
    resumed_requests: int = 0,
    cached_media_hits: int = 0,
    gov_snapshot: dict[str, Any] | None = None,
    valid_lineages: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generate usage_report.md combining legitimate execution lineages while isolating unrelated dev calls."""
    all_entries = ledger.load_entries()
    allowed_lineages = set(valid_lineages.keys()) if valid_lineages else {ledger.lineage_id}
    allowed_lineages.add(ledger.lineage_id)

    lineage_entries = [e for e in all_entries if e.get("lineage_id") in allowed_lineages]
    historical_entries = [e for e in all_entries if e.get("lineage_id") not in allowed_lineages]
    session_entries = [e for e in lineage_entries if e.get("run_id") == ledger.run_id]

    lin_agg = _aggregate_entries(lineage_entries)
    ses_agg = _aggregate_entries(session_entries)
    hist_agg = _aggregate_entries(historical_entries)

    avg_tokens = lin_agg["total"] / num_requests_completed if num_requests_completed else 0.0
    avg_cost = lin_agg["cost_usd"] / num_requests_completed if num_requests_completed else 0.0
    repair_calls = sum(1 for e in lineage_entries if e.get("operation_type") == "repair")

    lines = [
        "# Token Usage and Cost Report",
        "",
        f"- **Run ID:** `{ledger.run_id}`",
        f"- **Lineage ID:** `{ledger.lineage_id}`",
        f"- **Included legitimate lineages:** {', '.join(sorted(allowed_lineages))}",
        f"- **Ledger source:** `{ledger.path.name}`",
        f"- **Requests completed (submitted run denominator):** {num_requests_completed} (resumed from prior valid traces: {resumed_requests})",
        f"- **Previously cached media observations reused:** {cached_media_hits}",
        "",
        "## Cumulative Run Totals (Legitimate Execution Lineages)",
        "",
        f"- **Total model calls:** {lin_agg['calls']} (succeeded: {lin_agg['succeeded']}, failed: {lin_agg['failed']}, repairs: {repair_calls}, unresolved: {lin_agg['unresolved']}, unknown-usage: {lin_agg['unknown_usage']})",
        f"- **Total input tokens:** {lin_agg['prompt']:,}",
        f"- **Total output tokens:** {lin_agg['output']:,}",
        f"- **Total thinking tokens:** {lin_agg['thinking']:,}",
        f"- **Total cached tokens:** {lin_agg['cached']:,}",
        f"- **Total reported tokens:** {lin_agg['total']:,}",
        f"- **Average reported tokens per request ({num_requests_completed} requests):** {avg_tokens:,.1f}",
        f"- **Estimated total cost (USD):** ${lin_agg['cost_usd']:.4f}",
        f"- **Estimated cost per request (USD):** ${avg_cost:.6f}",
        f"- **Conservative unknown-usage liability:** {lin_agg['unknown_reserved_tokens']:,} tokens (~${lin_agg['unknown_reserved_cost_usd']:.4f})",
        "",
        "## Per-Lineage Breakdown",
        "",
        "| Lineage ID | Version Label | Calls | Succeeded | Failed | Repairs | Input | Output | Thinking | Cached | Total Tokens | Est. Cost (USD) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for lid in sorted(allowed_lineages):
        l_ents = [e for e in lineage_entries if e.get("lineage_id") == lid]
        la = _aggregate_entries(l_ents)
        l_rep = sum(1 for e in l_ents if e.get("operation_type") == "repair")
        lbl = (valid_lineages or {}).get(lid, "active")
        lines.append(
            f"| `{lid}` | {lbl} | {la['calls']} | {la['succeeded']} | {la['failed']} | {l_rep} | "
            f"{la['prompt']:,} | {la['output']:,} | {la['thinking']:,} | {la['cached']:,} | "
            f"{la['total']:,} | ${la['cost_usd']:.4f} |"
        )
    lines.extend([
        "",
        "## Current Session Consumption",
        "",
        f"- **Session calls:** {ses_agg['calls']} (failed: {ses_agg['failed']}, unresolved: {ses_agg['unresolved']}, unknown-usage: {ses_agg['unknown_usage']})",
        f"- **Session reported tokens:** {ses_agg['total']:,} (est. ${ses_agg['cost_usd']:.4f})",
        "",
        "## Historical Development Consumption (Unrelated Lineages, Excluded from Run Averages)",
        "",
        f"- **Historical calls:** {hist_agg['calls']} (tokens: {hist_agg['total']:,}, est. ${hist_agg['cost_usd']:.4f})",
    ])
    if gov_snapshot and gov_snapshot.get("stop_reason"):
        lines.append(f"- **Early stop reason:** {gov_snapshot['stop_reason']}")

    lines.extend([
        "",
        "## Per-Model Breakdown (Active Lineage)",
        "",
        "| Provider | Model | Calls | Failed | Unresolved | Unknown Usage | Input | Output | Thinking | Cached | Total Tokens | Est. Cost (USD) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m, v in sorted(lin_agg["by_model"].items()):
        lines.append(
            f"| {v['provider']} | `{m}` | {v['calls']} | {v['failed']} | {v['unresolved']} | {v['unknown_usage']} | "
            f"{v['prompt']:,} | {v['output']:,} | {v['thinking']:,} | {v['cached']:,} | "
            f"{v['total']:,} | ${v['cost_usd']:.4f} |"
        )
    lines.extend([
        "",
        "## Accounting Notes",
        "",
        "- Configured rate estimates are NOT guaranteed provider-billed charges (e.g. `gemini-3.5-flash` routes to `gemini-3.6-flash` at $0.75/1M input, $3.75/1M output+thinking through Dec 31, 2026).",
        "- Failed or interrupted calls without `usage_metadata` never have tokens fabricated; they retain conservative reserved liability.",
        "",
    ])

    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, report_path)
    return lin_agg
