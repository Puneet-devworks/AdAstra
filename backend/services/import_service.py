"""Safe CSV import, validation, and template generation service."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.models.schemas import CsvImportResponse


REQUIRED_CSV_COLUMNS = (
    "case_id",
    "campaign_id",
    "question",
    "budget_usd",
    "objective",
    "as_of",
)

VALID_OBJECTIVES = {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}


class ImportService:
    """Validates uploaded CSV optimization requests with size & safety checks."""

    def __init__(self, adapter: StorageAdapter, max_upload_bytes: int = 5 * 1024 * 1024) -> None:
        self._adapter = adapter
        self._max_upload_bytes = max_upload_bytes

    @staticmethod
    def get_csv_template() -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "case_id",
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
        ])
        writer.writerow([
            "imported_case_01",
            "camp_demo_01",
            "Allocate $300 to minimize cost per qualifying_order with complaint_rate <= 2.0%.",
            "300",
            "cost_per_outcome",
            "2026-10-15",
            "qualifying_order",
            "complaint_rate",
            "<=",
            "2.0",
            "35.0",
            "5.0",
        ])
        return buf.getvalue()

    def validate_and_import_csv(
        self,
        *,
        filename: str,
        raw_bytes: bytes,
        persist: bool = True,
    ) -> CsvImportResponse:
        safe_name = Path(filename or "upload.csv").name
        if not safe_name.lower().endswith(".csv"):
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                errors=["Only .csv files are permitted."],
            )

        if len(raw_bytes) > self._max_upload_bytes:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                errors=[f"File exceeds maximum allowed size of {self._max_upload_bytes} bytes."],
            )

        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                errors=["File must be valid UTF-8 encoded CSV."],
            )

        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                errors=["CSV file has no header row."],
            )

        missing_cols = [c for c in REQUIRED_CSV_COLUMNS if c not in reader.fieldnames]
        if missing_cols:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                errors=[f"Missing required CSV columns: {', '.join(missing_cols)}"],
            )

        errors: list[str] = []
        valid_rows: list[dict[str, Any]] = []
        row_count = 0

        for idx, row in enumerate(reader, start=2):
            row_count += 1
            cid = (row.get("case_id") or "").strip()
            camp_id = (row.get("campaign_id") or "").strip()
            question = (row.get("question") or "").strip()
            obj = (row.get("objective") or "").strip()
            as_of = (row.get("as_of") or "").strip()

            # Prevent CSV formula injection on string fields
            for field_name, val in (("case_id", cid), ("campaign_id", camp_id), ("question", question)):
                if val.startswith(("=", "+", "-", "@")):
                    errors.append(f"Row {idx}: '{field_name}' cannot start with formula character '{val[0]}'.")

            if not cid or not camp_id or not question:
                errors.append(f"Row {idx}: case_id, campaign_id, and question are required.")
            if obj not in VALID_OBJECTIVES:
                errors.append(f"Row {idx}: invalid objective '{obj}'.")
            try:
                budget = float(row.get("budget_usd") or 0)
                if budget <= 0:
                    errors.append(f"Row {idx}: budget_usd must be > 0.")
            except ValueError:
                errors.append(f"Row {idx}: budget_usd must be numeric.")
                budget = 0.0

            if len(as_of) != 10 or as_of[4] != "-" or as_of[7] != "-":
                errors.append(f"Row {idx}: as_of must be YYYY-MM-DD.")

            valid_rows.append({
                "case_id": cid,
                "campaign_id": camp_id,
                "question": question,
                "budget_usd": budget,
                "objective": obj,
                "as_of": as_of,
                "success_event": (row.get("success_event") or "qualifying_order").strip(),
                "secondary_metric": (row.get("secondary_metric") or "complaint_rate").strip(),
                "secondary_operator": (row.get("secondary_operator") or "<=").strip(),
                "secondary_limit_pct": float(row.get("secondary_limit_pct") or 2.0),
                "outcome_value_usd": float(row["outcome_value_usd"]) if row.get("outcome_value_usd") else None,
                "incentive_cost_usd": float(row.get("incentive_cost_usd") or 0.0),
            })

        if errors:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=row_count,
                imported_cases=0,
                errors=errors,
                preview=valid_rows[:5],
            )

        imported = self._adapter.save_imported_requests(valid_rows) if persist else 0
        return CsvImportResponse(
            valid=True,
            filename=safe_name,
            row_count=row_count,
            imported_cases=imported,
            errors=[],
            preview=valid_rows[:5],
        )
