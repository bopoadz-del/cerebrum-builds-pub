"""Customer-scoped repository helpers over the database adapter."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.core.errors import AppError, not_found, unprocessable
from app.core.time import iso_date, iso_datetime, now_utc
from app.db import schema
from app.integrations import database_adapter
from app.integrations.database_adapter import DatabaseError, is_unique_error


def new_id() -> str:
    return uuid.uuid4().hex


def ensure_ready() -> None:
    schema.ensure_schema()


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return iso_datetime(value) or ""
    if isinstance(value, date):
        return iso_date(value) or ""
    if isinstance(value, Decimal):
        text = format(value.normalize(), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def as_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def now() -> datetime:
    return now_utc()


def resolve_record(table: str, customer_id: str, record_id: str, label: str) -> dict[str, Any]:
    """Resolve a record inside the caller's customer first, so a foreign record is 404 before any role check."""
    ensure_ready()
    rows = database_adapter.read_rows(table, {"id": record_id}, customer_id=customer_id)
    if not rows:
        raise not_found(f"{label} not found")
    return rows[0]


def customer_rows(table: str, customer_id: str, *, order: str | list[str] | None = None) -> list[dict[str, Any]]:
    ensure_ready()
    return database_adapter.read_rows(table, None, order=order, customer_id=customer_id)


def insert_history(
    t: Any,
    customer_id: str,
    record_type: str,
    record_id: str,
    action_type: str,
    field: str,
    old_value: Any,
    new_value: Any,
    reason: Any,
    changed_by: str,
    changed_at: datetime | None = None,
) -> str:
    entry_id = new_id()
    when = changed_at or now()
    t.insert(
        "history",
        {
            "id": entry_id,
            "customer_id": customer_id,
            "record_type": record_type,
            "record_id": record_id,
            "action_type": action_type,
            "field": field,
            "old_value": as_text(old_value),
            "new_value": as_text(new_value),
            "reason": as_text(reason),
            "changed_by": changed_by,
            "changed_at": when,
        },
    )
    return entry_id


def history_for(customer_id: str, record_type: str, record_id: str) -> list[dict[str, Any]]:
    ensure_ready()
    rows = database_adapter.read_rows(
        "history",
        {"record_type": record_type, "record_id": record_id},
        order=["changed_at", "id"],
        customer_id=customer_id,
    )
    return [serialize_history(row) for row in rows]


def serialize_history(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "history_id": row["id"],
        "record_type": row["record_type"],
        "record_id": row["record_id"],
        "action_type": row["action_type"],
        "field": row["field"],
        "old_value": row.get("old_value") or "",
        "new_value": row.get("new_value") or "",
        "reason": row.get("reason") or "",
        "changed_by": row["changed_by"],
        "changed_at": iso_datetime(row["changed_at"]),
    }


def insert_catching_unique(t: Any, table: str, values: dict[str, Any], field: str | None = None, message: str | None = None) -> Any:
    try:
        return t.insert(table, values)
    except DatabaseError as exc:
        if is_unique_error(exc):
            raise unprocessable(message or "That value is already in use", field=field) from exc
        raise


def update_catching_unique(
    t: Any,
    table: str,
    values: dict[str, Any],
    where: dict[str, Any],
    field: str | None = None,
    message: str | None = None,
) -> int:
    try:
        return t.update(table, values, where)
    except DatabaseError as exc:
        if is_unique_error(exc):
            raise unprocessable(message or "That value is already in use", field=field) from exc
        raise


def require_choice(value: Any, choices: tuple[str, ...], field: str) -> str:
    if value not in choices:
        raise unprocessable(f"{field} must be one of {', '.join(choices)}", field=field)
    return value


def require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise unprocessable(f"{field} is required", field=field)
    return value.strip()
