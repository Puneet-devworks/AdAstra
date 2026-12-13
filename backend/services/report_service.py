"""Report generation service producing CSV and PDF exports from actual records."""

from __future__ import annotations

import csv
import io
from typing import Any, Literal

from backend.adapters.base import StorageAdapter
from backend.services.campaign_service import CampaignService


ReportType = Literal["performance", "optimization", "experiment", "audit"]


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_simple_pdf(title: str, lines: list[str]) -> bytes:
    """Generate a valid single-page PDF document from plain text lines (zero external deps)."""
    y = 750
    stream_lines = [
        "BT",
        "/F1 14 Tf",
        f"50 {y} Td",
        f"({_escape_pdf_text(title[:90])}) Tj",
        "/F1 9 Tf",
    ]
    y -= 24
    for line in lines[:48]:
        safe = line.encode("ascii", "replace").decode("ascii")[:105]
        stream_lines.append("0 -14 Td")
        stream_lines.append(f"({_escape_pdf_text(safe)}) Tj")
    stream_lines.append("ET")
    stream_bytes = "\n".join(stream_lines).encode("latin-1")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"\nendstream\nendobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return buf.getvalue()


class ReportService:
    """Generates downloadable CSV and PDF reports from persisted AdAstra records."""

    def __init__(self, adapter: StorageAdapter) -> None:
        self._adapter = adapter
        self._campaign_service = CampaignService(adapter)

    def _collect_rows(self, report_type: ReportType) -> tuple[str, list[str], list[list[Any]]]:
        if report_type == "performance":
            summary = self._campaign_service.get_dashboard_summary()
            headers = ["campaign_id", "title", "objective", "spend_usd", "confirmed_outcomes", "cost_per_outcome_usd"]
            rows = [
                [
                    t.get("campaign_id"),
                    t.get("title"),
                    t.get("objective"),
                    t.get("spend_usd"),
                    t.get("confirmed_outcomes"),
                    t.get("cost_per_outcome_usd"),
                ]
                for t in summary.performance_trends
            ]
            return "AdAstra Campaign Performance Report", headers, rows

        if report_type == "optimization":
            decisions = self._adapter.list_decisions(limit=100)
            headers = [
                "decision_id",
                "case_id",
                "campaign_id",
                "objective",
                "budget_usd",
                "unallocated_budget_usd",
                "projected_outcomes",
                "projected_net_value_usd",
                "provider_used",
                "validation_passed",
                "created_at",
            ]
            rows = [
                [
                    d.decision_id,
                    d.case_id,
                    d.campaign_id,
                    d.objective,
                    d.budget_usd,
                    d.unallocated_budget_usd,
                    d.projected_outcomes,
                    d.projected_net_value_usd,
                    d.provider_used,
                    d.validation_passed,
                    d.created_at,
                ]
                for d in decisions
            ]
            return "AdAstra Optimization Decisions Report", headers, rows

        if report_type == "experiment":
            comps = self._adapter.list_ab_comparisons()
            headers = ["comparison_id", "campaign_id", "arm_id", "pooled_spend_usd", "pooled_outcomes", "settled"]
            rows: list[list[Any]] = []
            for c in comps:
                for arm in c.arms:
                    rows.append([
                        c.comparison_id,
                        c.campaign_id,
                        arm.arm_id,
                        arm.pooled_spend_usd,
                        arm.pooled_outcomes,
                        arm.is_complete_settled,
                    ])
            return "AdAstra Experiment Comparisons Report", headers, rows

        # audit
        ledger = self._adapter.list_ai_usage(limit=100)
        headers = ["attempt_id", "case_id", "provider", "model", "operation_type", "final_status", "total_tokens", "estimated_cost_usd"]
        rows = [
            [
                e.get("attempt_id"),
                e.get("case_id"),
                e.get("provider"),
                e.get("model"),
                e.get("operation_type"),
                e.get("final_status"),
                e.get("total_tokens"),
                e.get("estimated_cost_usd"),
            ]
            for e in ledger
        ]
        return "AdAstra AI Usage & Audit Report", headers, rows

    def export_report(
        self,
        report_type: ReportType,
        fmt: Literal["csv", "pdf"],
    ) -> tuple[bytes, str, str]:
        title, headers, rows = self._collect_rows(report_type)
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(headers)
            writer.writerows(rows)
            return buf.getvalue().encode("utf-8"), "text/csv", f"adastra_{report_type}_report.csv"

        lines = [" | ".join(headers)]
        for r in rows:
            lines.append(" | ".join(str(x if x is not None else "-") for x in r))
        if not rows:
            lines.append("(No records available)")
        pdf_bytes = _build_simple_pdf(title, lines)
        return pdf_bytes, "application/pdf", f"adastra_{report_type}_report.pdf"
