"""Independent deterministic + selective semantic evaluator for Orchestrate outputs."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.adapters.context_builder import DATASET_DIR, build_case_context  # noqa: E402
from backend.engine.constraints import validate_plan  # noqa: E402


EXPECTED_HEADER = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def _parse_json_cell(raw: str, col_name: str, errors: list[str]) -> list[dict[str, Any]]:
    try:
        val = json.loads(raw)
        if not isinstance(val, list):
            errors.append(f"{col_name} must be a JSON array")
            return []
        return val
    except Exception as exc:
        errors.append(f"{col_name} invalid JSON: {exc}")
        return []


def _normalize_tokens(text: str) -> set[str]:
    """Tokenize underscore/hyphen/prose text and strip ordinary English plurals."""
    raw = re.findall(r"[a-z0-9]{2,}", text.lower().replace("_", " ").replace("-", " "))
    toks: set[str] = set()
    for w in raw:
        toks.add(w)
        if len(w) > 4 and w.endswith("es"):
            toks.add(w[:-2])
        elif len(w) > 3 and w.endswith("s"):
            toks.add(w[:-1])
    return toks


def _check_evidence_ref_relevance(ev_refs: list[dict[str, Any]], ctx: dict[str, Any]) -> list[str]:
    """Check that cited source_ids have details relevant to the actual authoritative record."""
    errors: list[str] = []
    record_tokens: dict[str, set[str]] = {}
    for d in ctx["deliveries"] + ctx["peer_deliveries"]:
        base_toks = _normalize_tokens(" ".join([
            str(d["scope_meta"].get("region") or ""),
            str(d["scope_meta"].get("country") or ""),
            str(d["scope_meta"].get("platform") or ""),
            str(d["ad_id"]),
            str(d["scope_id"]),
            str(d["delivery_id"]),
            str(d["delivery_date"]),
        ]))
        for o in d.get("outcomes", []):
            record_tokens[o["report_id"]] = base_toks | _normalize_tokens(" ".join([
                o["report_id"],
                o["event"],
                str(o["count"]) if o["count"] is not None else "pending",
                str(o.get("reported_on") or ""),
                str(o.get("settles_on") or ""),
                str(o.get("measurement_definition") or ""),
                "outcome install order download request unit delivery qualifying",
            ]))
        for sr in d.get("secondary_reports", []):
            record_tokens[sr["report_id"]] = base_toks | _normalize_tokens(" ".join([
                sr["report_id"],
                sr["metric"],
                str(sr["numerator"]) if sr["numerator"] is not None else "pending",
                str(sr["denominator"]) if sr["denominator"] is not None else "",
                str(sr.get("reported_on") or ""),
                str(sr.get("settles_on") or ""),
                "secondary metric rate limit uninstall return reject late fail pending settle cutoff",
            ]))

    for ref in ev_refs:
        if not isinstance(ref, dict):
            continue
        sid = (ref.get("source_id") or "").strip()
        detail = (ref.get("detail") or "").strip()
        hints = record_tokens.get(sid)
        if hints and detail:
            detail_toks = _normalize_tokens(detail)
            if not (detail_toks & hints):
                errors.append(
                    f"evidence_refs_json citation '{sid}' has detail unrelated to the underlying record: '{ref.get('detail')}'"
                )
    return errors


def evaluate_case(
    request: dict[str, str],
    pred_row: dict[str, str],
    trace_dir: Path | None = None,
) -> dict[str, Any]:
    """Evaluate one prediction row across Evidence, Reasoning, Decision, and Trace."""
    case_id = request["case_id"]
    ctx = build_case_context(request)
    errors: list[str] = []
    warnings: list[str] = []

    allocs = _parse_json_cell(pred_row.get("allocations_json", "[]"), "allocations_json", errors)
    metrics = _parse_json_cell(pred_row.get("decision_metrics_json", "[]"), "decision_metrics_json", errors)
    creatives = _parse_json_cell(pred_row.get("creative_recommendations_json", "[]"), "creative_recommendations_json", errors)
    comparisons = _parse_json_cell(pred_row.get("comparisons_json", "[]"), "comparisons_json", errors)
    ev_refs = _parse_json_cell(pred_row.get("evidence_refs_json", "[]"), "evidence_refs_json", errors)
    rationale = (pred_row.get("rationale") or "").strip()

    try:
        unalloc = float(pred_row.get("unallocated_budget_usd", "nan"))
    except ValueError:
        errors.append("unallocated_budget_usd is not numeric")
        unalloc = float("nan")

    v_err, v_warn = validate_plan(
        allocs,
        unalloc,
        metrics,
        comparisons,
        ev_refs,
        rationale,
        ctx,
        creative_recommendations=creatives,
    )
    errors.extend(v_err)
    warnings.extend(v_warn)
    errors.extend(_check_evidence_ref_relevance(ev_refs, ctx))

    # Optional trace check
    if trace_dir is not None:
        tpath = trace_dir / f"{case_id}.json"
        if not tpath.is_file():
            errors.append(f"Missing agent trace file {tpath.name}")
        else:
            try:
                tr = json.loads(tpath.read_text(encoding="utf-8"))
                ret = tr.get("retrieval") or {}
                if not ret.get("tool_calls"):
                    errors.append("Trace missing retrieval.tool_calls")
                val_st = (tr.get("validation") or {}).get("status")
                if val_st == "FAILED_SAFE_FALLBACK":
                    warnings.append("Agent fell back to safe unallocated plan after repair failure")
            except Exception as exc:
                errors.append(f"Invalid trace JSON: {exc}")

    verdict = "FAIL" if errors else ("WARN" if warnings else "PASS")
    return {"case_id": case_id, "verdict": verdict, "errors": errors, "warnings": warnings}


def build_judge_payload(request: dict[str, str], pred_row: dict[str, str], ctx: dict[str, Any]) -> str:
    """Build grounded prompt with authoritative evidence for selective semantic evaluation."""
    evidence_snapshot = {
        "scopes": ctx["scopes"],
        "aggregated_pairs": ctx["aggregated_pairs"],
        "reconstructed_ab_tests": ctx.get("reconstructed_ab_tests", {}),
    }
    return (
        "You are an independent marketing audit judge. Verify whether the prediction's rationale, "
        "comparisons, and evidence citations accurately reflect the authoritative records below. "
        "Reply with JSON: {\"verdict\": \"PASS\" | \"FAIL\", \"reason\": \"...\"}.\n\n"
        f"REQUEST: {json.dumps(request, ensure_ascii=False)}\n"
        f"AUTHORITATIVE_EVIDENCE: {json.dumps(evidence_snapshot, ensure_ascii=False)}\n"
        f"PREDICTION: {json.dumps(pred_row, ensure_ascii=False)}"
    )


def _selective_llm_judge(
    requests_by_id: dict[str, dict[str, str]],
    preds_by_id: dict[str, dict[str, str]],
    results: list[dict[str, Any]],
    client: Any = None,
    model_name: str = "gemini-3.5-flash",
    max_judge: int = 10,
    governor: Any = None,
    ledger: Any = None,
) -> dict[str, dict[str, str]]:
    """Run selective semantic LLM review with authoritative evidence, governor, and ledger."""
    from backend.engine.governor import (
        FATAL_ERROR_CATEGORIES,
        FatalApiError,
        UsageGovernor,
        classify_exception,
        compute_conservative_reservation,
        estimate_usage_cost,
    )
    from backend.engine.tools import extract_usage

    if client is None:
        from backend.engine.agent import create_gemini_client

        client, model_name, _ = create_gemini_client()
    if governor is None:
        governor = UsageGovernor(max_api_calls=max_judge)

    targets = [r for r in results if r["verdict"] == "WARN"][:max_judge]
    if not targets:
        targets = [r for r in results if r["verdict"] == "PASS"][: min(3, max_judge)]
    verdicts: dict[str, dict[str, str]] = {}
    for r in targets:
        cid = r["case_id"]
        req = requests_by_id[cid]
        pred = preds_by_id.get(cid, {})
        ctx = build_case_context(req)
        prompt = build_judge_payload(req, pred, ctx)
        est_tok, est_cost = compute_conservative_reservation(model_name, len(prompt), [], 512, 0)
        res = governor.reserve(est_tokens=est_tok, est_cost_usd=est_cost)
        attempt_id = (
            ledger.record_start(
                case_id=cid,
                model=model_name,
                operation_type="semantic_evaluation",
                attempt_number=1,
                reserved_tokens=est_tok,
                reserved_cost_usd=est_cost,
            )
            if ledger is not None
            else None
        )
        try:
            from google.genai import types

            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=512),
            )
            u = extract_usage(resp, model_name, "semantic_evaluation")
            governor.reconcile(res, u, actual_cost_usd=estimate_usage_cost(u), failed=False)
            if ledger is not None:
                ledger.record_attempt(
                    attempt_id=attempt_id,
                    case_id=cid,
                    model=model_name,
                    operation_type="semantic_evaluation",
                    attempt_number=1,
                    final_status="success",
                    usage=u,
                    reserved_tokens=est_tok,
                    reserved_cost_usd=est_cost,
                )
        except Exception as exc:
            cat, _, _ = classify_exception(exc)
            governor.reconcile(res, None, actual_cost_usd=None, failed=True)
            if ledger is not None:
                ledger.record_attempt(
                    attempt_id=attempt_id,
                    case_id=cid,
                    model=model_name,
                    operation_type="semantic_evaluation",
                    attempt_number=1,
                    final_status="failed",
                    usage=None,
                    reserved_tokens=est_tok,
                    reserved_cost_usd=est_cost,
                    error_category=cat,
                )
            if cat in FATAL_ERROR_CATEGORIES:
                governor.signal_fatal(f"{cat}: {str(exc)[:180]}")
                raise FatalApiError(str(exc)) from exc
            raise
        raw = (resp.text or "").strip()
        try:
            parsed = json.loads(raw)
            verdicts[cid] = {
                "verdict": str(parsed.get("verdict", "PASS")).upper(),
                "reason": str(parsed.get("reason", raw)),
            }
        except Exception:
            verdicts[cid] = {"verdict": "FAIL" if "FAIL" in raw.upper() else "PASS", "reason": raw.replace("\n", " ")}
    return verdicts


def validate_csv_structure(in_path: Path, pred_path: Path) -> tuple[list[dict[str, str]], list[dict[str, str]], list[str]]:
    """Validate CSV header, missing/duplicate case_ids, and extra rows."""
    csv_errors: list[str] = []
    with in_path.open(newline="", encoding="utf-8") as f:
        requests = list(csv.DictReader(f))
    with pred_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if list(reader.fieldnames or []) != EXPECTED_HEADER:
            csv_errors.append(f"CSV header mismatch: {reader.fieldnames} != {EXPECTED_HEADER}")
        pred_rows = list(reader)

    req_ids = [r["case_id"] for r in requests]
    pred_ids = [r.get("case_id", "") for r in pred_rows]
    dup_ids = [cid for cid, cnt in Counter(pred_ids).items() if cnt > 1]
    if dup_ids:
        csv_errors.append(f"Duplicate case_id(s) in predictions: {dup_ids[:10]}")
    extra_ids = sorted(set(pred_ids) - set(req_ids))
    if extra_ids:
        csv_errors.append(f"Extra unexpected case_id(s) in predictions: {extra_ids[:10]}")
    missing_ids = sorted(set(req_ids) - set(pred_ids))
    if missing_ids:
        csv_errors.append(f"Missing case_id(s) in predictions: {missing_ids[:10]}")
    return requests, pred_rows, csv_errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Orchestrate output CSV")
    parser.add_argument("--input", type=Path, default=DATASET_DIR / "marketing_requests.csv")
    parser.add_argument("--predictions", type=Path, default=REPO_ROOT / "output.csv")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--sample", action="store_true", help="Evaluate sample_run_output.csv")
    parser.add_argument("--sample-gold", action="store_true", help="Evaluate dataset/sample_output.csv")
    parser.add_argument("--check-traces", action="store_true", help="Require code/traces/<case_id>.json")
    parser.add_argument("--llm-judge", action="store_true", help="Run selective Gemini semantic judge on WARNs")
    args = parser.parse_args()

    if args.sample_gold:
        in_path = DATASET_DIR / "sample_marketing_requests.csv"
        pred_path = DATASET_DIR / "sample_output.csv"
        report_path = args.report or (CODE_DIR / "evaluation" / "sample_gold_evaluation.md")
        trace_dir = None
    elif args.sample:
        in_path = DATASET_DIR / "sample_marketing_requests.csv"
        pred_path = REPO_ROOT / "sample_run_output.csv" if args.predictions == REPO_ROOT / "output.csv" else args.predictions
        report_path = args.report or (CODE_DIR / "evaluation" / "sample_evaluation.md")
        trace_dir = CODE_DIR / "traces" if args.check_traces else None
    else:
        in_path = args.input
        pred_path = args.predictions
        report_path = args.report or (CODE_DIR / "evaluation" / "evaluation.md")
        trace_dir = CODE_DIR / "traces" if args.check_traces else None

    requests, pred_rows, csv_errors = validate_csv_structure(in_path, pred_path)
    preds = {r["case_id"]: r for r in pred_rows}

    results: list[dict[str, Any]] = []
    for req in requests:
        cid = req["case_id"]
        if cid not in preds:
            results.append({"case_id": cid, "verdict": "FAIL", "errors": ["Missing case_id in predictions"], "warnings": []})
        else:
            results.append(evaluate_case(req, preds[cid], trace_dir=trace_dir))

    judge_notes: dict[str, dict[str, str]] = {}
    if args.llm_judge:
        judge_notes = _selective_llm_judge({r["case_id"]: r for r in requests}, preds, results)
        for r in results:
            jn = judge_notes.get(r["case_id"])
            if jn and jn["verdict"] == "FAIL":
                r["errors"].append(f"LLM_JUDGE: {jn['reason']}")
                r["verdict"] = "FAIL"

    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for r in results:
        counts[r["verdict"]] += 1

    lines = [
        "# Campaign Allocation Evaluation Report",
        "",
        f"- **Requests file:** `{in_path.name}` ({len(requests)} rows)",
        f"- **Predictions file:** `{pred_path.name}` ({len(pred_rows)} rows, csv_errors={len(csv_errors)})",
        f"- **PASS:** {counts['PASS']} | **WARN:** {counts['WARN']} | **FAIL:** {counts['FAIL']}",
        "",
    ]
    if csv_errors:
        lines.extend(["## CSV Structure Errors", ""] + [f"- {e}" for e in csv_errors] + [""])
    lines.extend([
        "## Per-Case Verdicts",
        "",
        "| `case_id` | Verdict | Notes |",
        "| --- | --- | --- |",
    ])
    for r in results:
        notes_parts = [f"ERROR: {e}" for e in r["errors"]] + [f"WARN: {w}" for w in r["warnings"]]
        if r["case_id"] in judge_notes:
            notes_parts.append(f"LLM_JUDGE: {judge_notes[r['case_id']]['reason']}")
        notes = "; ".join(notes_parts) if notes_parts else "OK"
        lines.append(f"| `{r['case_id']}` | **{r['verdict']}** | {notes} |")
    lines.append("")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Evaluated {len(results)} cases (csv_errors={len(csv_errors)}): PASS={counts['PASS']}, WARN={counts['WARN']}, FAIL={counts['FAIL']}")
    print(f"Wrote {report_path}")


if __name__ == "__main__":
    main()
