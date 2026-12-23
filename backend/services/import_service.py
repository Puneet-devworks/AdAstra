"""Safe CSV import, validation, and template generation service for requests and evidence."""

from __future__ import annotations

import csv
import datetime as dt
import io
import math
import uuid
from pathlib import Path
from typing import Any, Literal

from backend.adapters.base import StorageAdapter
from backend.models.domain import DEMO_WORKSPACE_ID
from backend.models.schemas import CsvImportResponse


REQUIRED_REQUEST_COLUMNS = (
    "case_id",
    "campaign_id",
    "question",
    "budget_usd",
    "objective",
    "as_of",
)

REQUIRED_PERFORMANCE_COLUMNS = (
    "delivery_id",
    "campaign_id",
    "scope_id",
    "ad_id",
    "spend_usd",
    "delivery_date",
    "event",
    "outcome_count",
    "reported_on",
)

VALID_OBJECTIVES = {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}


def _is_valid_date(s: str) -> bool:
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _parse_finite_float(raw: Any, field_name: str, row_idx: int, errors: list[str], *, min_val: float | None = None) -> float | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        val = float(raw)
        if not math.isfinite(val):
            errors.append(f"Row {row_idx}: {field_name} must be finite.")
            return None
        if min_val is not None and val < min_val:
            errors.append(f"Row {row_idx}: {field_name} must be >= {min_val}.")
            return None
        return val
    except ValueError:
        errors.append(f"Row {row_idx}: {field_name} must be numeric.")
        return None


class ImportService:
    """Validates uploaded CSV optimization requests and performance evidence with safety checks."""

    def __init__(self, adapter: StorageAdapter, max_upload_bytes: int = 5 * 1024 * 1024) -> None:
        self._adapter = adapter
        self._max_upload_bytes = max_upload_bytes

    @property
    def max_upload_bytes(self) -> int:
        return self._max_upload_bytes

    @staticmethod
    def get_csv_template(kind: Literal["requests", "performance"] = "requests") -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        if kind == "performance":
            writer.writerow(
                list(REQUIRED_PERFORMANCE_COLUMNS)
                + ["status", "settles_on", "secondary_metric", "secondary_numerator", "secondary_denominator"]
            )
            writer.writerow([
                "del_imp_01",
                "camp_demo_01",
                "scope_101",
                "ad_101",
                "120.0",
                "2026-10-14",
                "qualifying_order",
                "14",
                "2026-10-15",
                "confirmed",
                "",
                "complaint_rate",
                "1",
                "100",
            ])
            return buf.getvalue()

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

    def _read_and_check_csv(self, filename: str, raw_bytes: bytes) -> tuple[str, csv.DictReader | None, list[str]]:
        safe_name = Path(filename or "upload.csv").name
        if not safe_name.lower().endswith(".csv"):
            return safe_name, None, ["Only .csv files are permitted."]
        if len(raw_bytes) > self._max_upload_bytes:
            return safe_name, None, [f"File exceeds maximum allowed size of {self._max_upload_bytes} bytes."]
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            return safe_name, None, ["File must be valid UTF-8 encoded CSV."]
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            return safe_name, None, ["CSV file has no header row."]
        return safe_name, reader, []

    def validate_and_import_csv(
        self,
        *,
        filename: str,
        raw_bytes: bytes,
        persist: bool = True,
        kind: Literal["requests", "performance"] = "requests",
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> CsvImportResponse:
        safe_name, reader, pre_errors = self._read_and_check_csv(filename, raw_bytes)
        if pre_errors or reader is None:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                import_kind=kind,
                errors=pre_errors,
            )

        if kind == "performance":
            return self._import_performance_csv(safe_name, reader, persist=persist, workspace_id=workspace_id)

        missing_cols = [c for c in REQUIRED_REQUEST_COLUMNS if c not in (reader.fieldnames or [])]
        if missing_cols:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                import_kind=kind,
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

            for field_name, val in (("case_id", cid), ("campaign_id", camp_id), ("question", question)):
                if val.startswith(("=", "+", "-", "@")):
                    errors.append(f"Row {idx}: '{field_name}' cannot start with formula character '{val[0]}'.")

            if not cid or not camp_id or not question:
                errors.append(f"Row {idx}: case_id, campaign_id, and question are required.")
            elif self._adapter.get_campaign(camp_id, workspace_id=workspace_id) is None:
                errors.append(f"Row {idx}: unknown campaign_id '{camp_id}'.")
            if obj not in VALID_OBJECTIVES:
                errors.append(f"Row {idx}: invalid objective '{obj}'.")

            budget = _parse_finite_float(row.get("budget_usd"), "budget_usd", idx, errors, min_val=0.01)
            sec_lim = _parse_finite_float(row.get("secondary_limit_pct") or 2.0, "secondary_limit_pct", idx, errors, min_val=0.0)
            out_val = _parse_finite_float(row.get("outcome_value_usd"), "outcome_value_usd", idx, errors, min_val=0.0)
            inc_val = _parse_finite_float(row.get("incentive_cost_usd") or 0.0, "incentive_cost_usd", idx, errors, min_val=0.0)

            if not _is_valid_date(as_of):
                errors.append(f"Row {idx}: as_of must be a valid YYYY-MM-DD calendar date.")

            valid_rows.append({
                "case_id": cid,
                "campaign_id": camp_id,
                "question": question,
                "budget_usd": budget or 0.0,
                "objective": obj,
                "as_of": as_of,
                "success_event": (row.get("success_event") or "qualifying_order").strip(),
                "secondary_metric": (row.get("secondary_metric") or "complaint_rate").strip(),
                "secondary_operator": (row.get("secondary_operator") or "<=").strip(),
                "secondary_limit_pct": sec_lim if sec_lim is not None else 2.0,
                "outcome_value_usd": out_val,
                "incentive_cost_usd": inc_val if inc_val is not None else 0.0,
            })

        if errors:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=row_count,
                imported_cases=0,
                import_kind=kind,
                errors=errors,
                preview=valid_rows[:5],
            )

        imported = self._adapter.save_imported_requests(valid_rows, workspace_id=workspace_id) if persist else 0
        if persist:
            self._adapter.record_import_history({
                "import_id": f"imp_{uuid.uuid4().hex[:10]}",
                "kind": kind,
                "filename": safe_name,
                "row_count": row_count,
                "imported_count": imported,
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }, workspace_id=workspace_id)
        return CsvImportResponse(
            valid=True,
            filename=safe_name,
            row_count=row_count,
            imported_cases=imported,
            import_kind=kind,
            errors=[],
            preview=valid_rows[:5],
        )

    def _import_performance_csv(
        self,
        safe_name: str,
        reader: csv.DictReader,
        *,
        persist: bool,
        workspace_id: str = DEMO_WORKSPACE_ID,
    ) -> CsvImportResponse:
        missing_cols = [c for c in REQUIRED_PERFORMANCE_COLUMNS if c not in (reader.fieldnames or [])]
        if missing_cols:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=0,
                imported_cases=0,
                import_kind="performance",
                errors=[f"Missing required CSV columns: {', '.join(missing_cols)}"],
            )

        errors: list[str] = []
        preview: list[dict[str, Any]] = []
        records: list[dict[str, Any]] = []
        row_count = 0

        for idx, row in enumerate(reader, start=2):
            row_count += 1
            did = (row.get("delivery_id") or "").strip()
            cid = (row.get("campaign_id") or "").strip()
            sid = (row.get("scope_id") or "").strip()
            aid = (row.get("ad_id") or "").strip()
            ddate = (row.get("delivery_date") or "").strip()
            rdate = (row.get("reported_on") or "").strip()
            event = (row.get("event") or "").strip()
            status = (row.get("status") or "confirmed").strip()
            settles_on = (row.get("settles_on") or "").strip() or None

            if not did or not cid or not sid or not aid or not event:
                errors.append(f"Row {idx}: delivery_id, campaign_id, scope_id, ad_id, and event are required.")
            else:
                if self._adapter.get_campaign(cid, workspace_id=workspace_id) is None:
                    errors.append(f"Row {idx}: unknown campaign_id '{cid}'.")
                else:
                    valid_scopes = {s.scope_id for s in self._adapter.list_scopes(cid, workspace_id=workspace_id)}
                    valid_ads = {a.ad_id for a in self._adapter.list_ads(cid, workspace_id=workspace_id)}
                    if sid not in valid_scopes:
                        errors.append(f"Row {idx}: scope_id '{sid}' does not belong to campaign '{cid}'.")
                    if aid not in valid_ads:
                        errors.append(f"Row {idx}: ad_id '{aid}' does not belong to campaign '{cid}'.")

            if not _is_valid_date(ddate) or not _is_valid_date(rdate):
                errors.append(f"Row {idx}: delivery_date and reported_on must be valid YYYY-MM-DD dates.")
            if settles_on is not None and not _is_valid_date(settles_on):
                errors.append(f"Row {idx}: settles_on must be a valid YYYY-MM-DD date.")

            spend = _parse_finite_float(row.get("spend_usd"), "spend_usd", idx, errors, min_val=0.0)

            raw_cnt = (row.get("outcome_count") or "").strip()
            ocount: int | None = None
            if raw_cnt != "":
                try:
                    ocount = int(raw_cnt)
                    if ocount < 0:
                        errors.append(f"Row {idx}: outcome_count must be >= 0.")
                except ValueError:
                    errors.append(f"Row {idx}: outcome_count must be an integer.")

            sec_metric = (row.get("secondary_metric") or "").strip()
            sec_num_raw = (row.get("secondary_numerator") or "").strip()
            sec_den_raw = (row.get("secondary_denominator") or "").strip()
            sec_num: int | None = None
            sec_den: int | None = None
            if sec_metric:
                if sec_num_raw != "":
                    try:
                        sec_num = int(sec_num_raw)
                        if sec_num < 0:
                            errors.append(f"Row {idx}: secondary_numerator must be >= 0.")
                    except ValueError:
                        errors.append(f"Row {idx}: secondary_numerator must be an integer.")
                if sec_den_raw != "":
                    try:
                        sec_den = int(sec_den_raw)
                        if sec_den <= 0:
                            errors.append(f"Row {idx}: secondary_denominator must be > 0.")
                    except ValueError:
                        errors.append(f"Row {idx}: secondary_denominator must be an integer.")

            preview.append({"delivery_id": did, "campaign_id": cid, "spend_usd": spend, "outcome_count": ocount})
            records.append({
                "record_type": "delivery",
                "record_id": did,
                "payload": {
                    "delivery_id": did,
                    "campaign_id": cid,
                    "scope_id": sid,
                    "ad_id": aid,
                    "spend_usd": spend or 0.0,
                    "delivery_date": ddate,
                },
            })
            records.append({
                "record_type": "outcome_report",
                "record_id": f"out_{did}_{event}",
                "payload": {
                    "report_id": f"out_{did}_{event}",
                    "delivery_id": did,
                    "event": event,
                    "count": ocount,
                    "status": status,
                    "reported_on": rdate,
                    "settles_on": settles_on,
                },
            })
            if sec_metric:
                records.append({
                    "record_type": "secondary_report",
                    "record_id": f"sec_{did}_{sec_metric}",
                    "payload": {
                        "report_id": f"sec_{did}_{sec_metric}",
                        "delivery_id": did,
                        "metric": sec_metric,
                        "numerator": sec_num,
                        "denominator": sec_den,
                        "status": status,
                        "reported_on": rdate,
                        "settles_on": settles_on,
                    },
                })

        if errors:
            return CsvImportResponse(
                valid=False,
                filename=safe_name,
                row_count=row_count,
                imported_cases=0,
                import_kind="performance",
                errors=errors,
                preview=preview[:5],
            )

        imported = self._adapter.save_imported_evidence(records, workspace_id=workspace_id) if persist else 0
        if persist:
            self._adapter.record_import_history({
                "import_id": f"imp_{uuid.uuid4().hex[:10]}",
                "kind": "performance",
                "filename": safe_name,
                "row_count": row_count,
                "imported_count": imported,
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }, workspace_id=workspace_id)
        return CsvImportResponse(
            valid=True,
            filename=safe_name,
            row_count=row_count,
            imported_cases=imported,
            import_kind="performance",
            errors=[],
            preview=preview[:5],
        )
