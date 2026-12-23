"""Report generation service producing paginated PDF and CSV exports from actual records."""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Literal

from backend.adapters.base import StorageAdapter
from backend.models.domain import DEMO_WORKSPACE_ID
from backend.services.campaign_service import CampaignService


ReportType = Literal["performance", "optimization", "experiment", "audit"]


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_paginated_pdf(title: str, lines: list[str], lines_per_page: int = 46) -> bytes:
    """Generate a valid multi-page PDF document without silent truncation."""
    if not lines:
        lines = ["(No records available)"]

    pages_lines: list[list[str]] = [
        lines[i : i + lines_per_page] for i in range(0, len(lines), lines_per_page)
    ]
    total_pages = len(pages_lines)

    # Object numbering:
    # 1: Catalog, 2: Pages, 3: Font, then for each page i: (4 + 2*i) Page, (5 + 2*i) Content
    font_obj_id = 3
    page_obj_ids = [4 + 2 * i for i in range(total_pages)]
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)

    objects: list[bytes] = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        f"2 0 obj << /Type /Pages /Kids [{kids_str}] /Count {total_pages} >> endobj\n".encode("ascii"),
        b"3 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]

    for page_idx, chunk in enumerate(pages_lines):
        page_id = 4 + 2 * page_idx
        content_id = 5 + 2 * page_idx
        header_txt = f"{title} (Page {page_idx + 1}/{total_pages})"
        stream_cmds = [
            "BT",
            "/F1 12 Tf",
            "45 755 Td",
            f"({_escape_pdf_text(header_txt[:95])}) Tj",
            "/F1 8.5 Tf",
            "0 -10 Td",
        ]
        for line in chunk:
            safe = line.encode("ascii", "replace").decode("ascii")[:110]
            stream_cmds.append("0 -14 Td")
            stream_cmds.append(f"({_escape_pdf_text(safe)}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")

        objects.append(
            f"{page_id} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_obj_id} 0 R >> >> >> endobj\n".encode("ascii")
        )
        objects.append(
            f"{content_id} 0 obj << /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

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
    """Generates downloadable CSV and paginated PDF reports from persisted AdAstra records."""

    def __init__(self, adapter: StorageAdapter) -> None:
        self._adapter = adapter
        self._campaign_service = CampaignService(adapter)

    def _collect_rows(
        self, report_type: ReportType, workspace_id: str = DEMO_WORKSPACE_ID
    ) -> tuple[str, list[str], list[list[Any]]]:
        if report_type == "performance":
            summary = self._campaign_service.get_dashboard_summary(workspace_id=workspace_id)
            headers = ["campaign_id", "title", "objective", "spend_usd", "confirmed_outcomes", "cost_per_outcome_usd", "net_value_usd"]
            rows = [
                [
                    t.get("campaign_id"),
                    t.get("title"),
                    t.get("objective"),
                    t.get("spend_usd"),
                    t.get("confirmed_outcomes"),
                    t.get("cost_per_outcome_usd"),
                    t.get("net_value_usd"),
                ]
                for t in summary.performance_trends
                if not t.get("summary_meta")
            ]
            return "AdAstra Campaign Performance Report", headers, rows

        if report_type == "optimization":
            decisions = self._adapter.list_decisions(limit=100, workspace_id=workspace_id)
            headers = [
                "decision_id",
                "case_id",
                "campaign_id",
                "objective",
                "budget_usd",
                "unallocated_budget_usd",
                "allocations",
                "projected_outcomes",
                "projected_net_value_usd",
                "evidence_count",
                "validation_passed",
                "validation_errors",
                "provider_used",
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
                    json.dumps([a.model_dump() for a in d.allocations]),
                    d.projected_outcomes,
                    d.projected_net_value_usd,
                    len(d.evidence_refs),
                    d.validation_passed,
                    "; ".join(d.validation_errors),
                    d.provider_used,
                    d.created_at,
                ]
                for d in decisions
            ]
            return "AdAstra Optimization Decisions Report", headers, rows

        if report_type == "experiment":
            comps = self._adapter.list_ab_comparisons(workspace_id=workspace_id)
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

        ledger = self._adapter.list_ai_usage(limit=100, workspace_id=workspace_id)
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
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> tuple[bytes, str, str]:
        title, headers, rows = self._collect_rows(report_type, workspace_id=workspace_id)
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
        pdf_bytes = _build_paginated_pdf(title, lines)
        return pdf_bytes, "application/pdf", f"adastra_{report_type}_report.pdf"
