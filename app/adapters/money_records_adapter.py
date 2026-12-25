"""Read cost and budget CSV/XLSX rows with persisted mappings, exact decimals and named refusals."""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal
from typing import Any

from app.errors import ApiError, as_decimal, decimal_text
from app.money import parse_period


REQUIRED_COLUMN_FIELDS = (
    "building_column", "cost_code_column", "period_column", "amount_column", "currency_column",
)


def read_table(content: bytes, filename: str) -> tuple[list[str], list[dict[str, Any]]]:
    lower = (filename or "").lower()
    is_xlsx = lower.endswith(".xlsx") or content[:2] == b"PK"
    if is_xlsx:
        try:
            from openpyxl import load_workbook
        except Exception as exc:  # noqa: BLE001
            raise ApiError(503, "openpyxl is required to read XLSX workbooks") from exc
        try:
            wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            ws = wb.active
            raw_rows = list(ws.iter_rows(values_only=True))
        except Exception as exc:  # noqa: BLE001
            raise ApiError(422, "the XLSX workbook could not be read", field="file") from exc
        if not raw_rows:
            raise ApiError(422, "the workbook is empty", field="file")
        headers = [str(h).strip() if h is not None else "" for h in raw_rows[0]]
        data_rows: list[dict[str, Any]] = []
        n = 0
        for raw in raw_rows[1:]:
            if all(cell is None or str(cell).strip() == "" for cell in raw):
                continue
            n += 1
            values = {}
            for idx, header in enumerate(headers):
                if not header:
                    continue
                values[header] = raw[idx] if idx < len(raw) else None
            data_rows.append({"row_number": n, "values": values})
        return headers, data_rows
    # CSV
    text = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ApiError(422, "the CSV file could not be decoded", field="file")
    lines = text.splitlines()
    if not lines:
        raise ApiError(422, "the CSV file is empty", field="file")
    delimiter = ","
    if lines[0].count(",") == 0 and lines[0].count(";") > 0:
        delimiter = ";"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    if not rows:
        raise ApiError(422, "the CSV file is empty", field="file")
    headers = [str(h).strip() for h in rows[0]]
    data_rows = []
    n = 0
    for raw in rows[1:]:
        if all(str(cell).strip() == "" for cell in raw):
            continue
        n += 1
        values = {}
        for idx, header in enumerate(headers):
            if not header:
                continue
            values[header] = raw[idx] if idx < len(raw) else ""
        data_rows.append({"row_number": n, "values": values})
    return headers, data_rows


def columns_from_request(data: dict[str, Any], mapping_columns: dict[str, Any] | None = None) -> dict[str, str]:
    mapping_columns = mapping_columns or {}
    columns = {
        "building_column": str(data.get("building_column") or mapping_columns.get("building_column") or "").strip(),
        "cost_code_column": str(data.get("cost_code_column") or mapping_columns.get("cost_code_column") or "").strip(),
        "period_column": str(data.get("period_column") or mapping_columns.get("period_column") or "").strip(),
        "amount_column": str(data.get("amount_column") or mapping_columns.get("amount_column") or "").strip(),
        "currency_column": str(data.get("currency_column") or mapping_columns.get("currency_column") or "").strip(),
    }
    for field in REQUIRED_COLUMN_FIELDS:
        if not columns[field]:
            raise ApiError(422, f"{field} is required", field=field)
    return columns


def parse_rows(
    content: bytes,
    filename: str,
    columns: dict[str, str],
) -> dict[str, Any]:
    headers, data_rows = read_table(content, filename)
    missing_columns = [columns[f] for f in REQUIRED_COLUMN_FIELDS if columns[f] not in headers]
    if missing_columns:
        raise ApiError(422, f"the workbook is missing the named columns: {', '.join(missing_columns)}", field="file")
    accepted: list[dict[str, Any]] = []
    refused_rows: list[dict[str, Any]] = []
    rows_left_out: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, str, str, str], int] = {}
    for row in data_rows:
        values = row["values"]
        reasons: list[str] = []
        building_code = str(values.get(columns["building_column"]) or "").strip()
        cost_code = str(values.get(columns["cost_code_column"]) or "").strip()
        period_raw = values.get(columns["period_column"])
        amount_raw = values.get(columns["amount_column"])
        currency_raw = str(values.get(columns["currency_column"]) or "").strip().upper()
        if not building_code:
            reasons.append(f"{columns['building_column']} is missing")
        if not cost_code:
            reasons.append(f"{columns['cost_code_column']} is missing")
        period = str(period_raw or "").strip()
        if not period:
            reasons.append(f"{columns['period_column']} is missing")
        else:
            try:
                parse_period(period)
            except ApiError:
                reasons.append(f"{columns['period_column']} is not in YYYY-MM form")
        amount: Decimal | None = None
        if amount_raw is None or str(amount_raw).strip() == "":
            reasons.append(f"{columns['amount_column']} is missing")
        else:
            try:
                amount = as_decimal(amount_raw, columns["amount_column"], places=2, minimum=Decimal("0"))
            except ApiError as exc:
                reasons.append(f"{columns['amount_column']} is not a valid non-negative amount")
        if not re.fullmatch(r"[A-Z]{3}", currency_raw):
            reasons.append(f"{columns['currency_column']} must be a three-letter currency code")
        if reasons:
            refused_rows.append({
                "row_number": row["row_number"],
                "reasons": reasons,
                "reason": "; ".join(reasons),
                "raw": {k: (str(v) if v is not None else None) for k, v in values.items()},
            })
            continue
        assert amount is not None
        key = (building_code, cost_code, period, currency_raw, decimal_text(amount))
        if key in seen:
            rows_left_out.append({
                "row_number": row["row_number"],
                "reason": f"listed twice; first at row {seen[key]}",
                "first_row_number": seen[key],
            })
            continue
        seen[key] = row["row_number"]
        accepted.append({
            "row_number": row["row_number"],
            "building_code": building_code,
            "cost_code": cost_code,
            "period": period,
            "amount": decimal_text(amount),
            "currency": currency_raw,
        })
    return {
        "headers": headers,
        "accepted": accepted,
        "accepted_rows": len(accepted),
        "refused_rows": refused_rows,
        "rows_left_out": rows_left_out,
    }
