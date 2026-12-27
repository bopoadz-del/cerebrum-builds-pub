"""Concrete and ambient temperature readings against a pour whose concrete is placed."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal, require_permission
from app.core.errors import conflict, not_found, unprocessable
from app.db import repo
from app.integrations import database_adapter, pint_adapter
from app.services import corrections_service

_RECORD = "reading"
_FOUR = Decimal("0.0001")


def _decimal(number: float) -> Decimal:
    return Decimal(str(number)).quantize(_FOUR, rounding=ROUND_HALF_UP)


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "reading_id": row["id"],
        "pour_id": row["pour_id"],
        "taken_at": clock.iso_datetime(row["taken_at"]),
        "point": row["point"],
        "concrete_temp_c": repo.as_number(row.get("concrete_temp_c")),
        "ambient_temp_c": repo.as_number(row.get("ambient_temp_c")),
        "recorded_by": row["recorded_by"],
        "recorded_at": clock.iso_datetime(row.get("recorded_at")),
    }


def _read_reading_in_tx(t: Any, reading_id: str) -> dict[str, Any]:
    rows = t.read("temperature_readings", {"id": reading_id})
    if not rows:
        raise not_found("Temperature reading not found")
    return rows[0]


def _read_pour_in_tx(t: Any, pour_id: str) -> dict[str, Any]:
    rows = t.read("pours", {"id": pour_id})
    if not rows:
        raise not_found("Pour not found")
    return rows[0]


def record_reading(
    principal: Principal,
    pour_id: str,
    taken_at: datetime,
    point: str,
    concrete_temp_c: float,
    ambient_temp_c: float,
) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.READING_RECORD)
    clean_point = repo.require_text(point, "point")
    when = clock.parse_datetime(taken_at, field="taken_at")
    if clock.is_future_datetime(when):
        raise unprocessable("taken_at cannot be in the future", field="taken_at")
    concrete = _decimal(pint_adapter.validate_temperature(concrete_temp_c, "concrete", field="concrete_temp_c"))
    ambient = _decimal(pint_adapter.validate_temperature(ambient_temp_c, "ambient", field="ambient_temp_c"))
    customer_id = principal.customer_id
    now = repo.now()
    reading_id = repo.new_id()

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        if pour["stage"] not in policy.PLACED_STAGES:
            raise conflict(
                f"A temperature reading can be recorded only after the pour's concrete is placed; the pour is {pour['stage']}"
            )
        placed_at = pour.get("placed_at")
        if placed_at is not None and when < placed_at:
            raise unprocessable(
                "taken_at cannot be before the recorded concrete placement time",
                field="taken_at",
            )
        existing = t.read(
            "temperature_readings",
            {"pour_id": pour_id, "taken_at": when, "point": clean_point},
        )
        if existing:
            raise unprocessable(
                "A reading for this pour at this time and point is already recorded",
                field="point",
            )
        repo.insert_catching_unique(
            t,
            "temperature_readings",
            {
                "id": reading_id,
                "customer_id": customer_id,
                "pour_id": pour_id,
                "taken_at": when,
                "point": clean_point,
                "concrete_temp_c": concrete,
                "ambient_temp_c": ambient,
                "recorded_by": principal.user_id,
                "recorded_at": now,
                "updated_at": now,
            },
            field="point",
            message="A reading for this pour at this time and point is already recorded",
        )

    database_adapter.run_and_retry(work, customer_id)
    return {
        "reading_id": reading_id,
        "pour_id": pour_id,
        "taken_at": clock.iso_datetime(when),
        "point": clean_point,
        "concrete_temp_c": float(concrete),
        "ambient_temp_c": float(ambient),
        "recorded_by": principal.user_id,
    }


def list_readings(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.READ)
    repo.ensure_ready()
    rows = repo.customer_rows("temperature_readings", principal.customer_id)
    rows = [row for row in rows if row.get("pour_id") == pour_id]
    rows.sort(key=lambda row: (row.get("taken_at"), row.get("id")))
    readings = []
    for row in rows:
        item = _serialize(row)
        item["history"] = repo.history_for(principal.customer_id, _RECORD, row["id"])
        readings.append(item)
    return {"readings": readings, "total": len(readings)}


def correct_reading(
    principal: Principal,
    reading_id: str,
    field: str,
    new_value: str,
    reason: str,
) -> dict[str, Any]:
    row = repo.resolve_record("temperature_readings", principal.customer_id, reading_id, "Temperature reading")
    corrections_service.require_whitelisted(_RECORD, field)
    clean_reason = repo.require_text(reason, "reason")
    pour = repo.resolve_record("pours", principal.customer_id, row["pour_id"], "Pour")
    locked_now = pour["stage"] == "closed"
    corrections_service.authorize(principal, _RECORD, entered_by=row.get("recorded_by"), locked=locked_now)

    if field == "taken_at":
        parsed: Any = corrections_service.datetime_value(new_value)
        if clock.is_future_datetime(parsed):
            raise unprocessable("new_value cannot be in the future for taken_at", field="new_value")
    elif field == "point":
        parsed = corrections_service.text_value(new_value)
    elif field in ("concrete_temp_c", "ambient_temp_c"):
        kind = "concrete" if field == "concrete_temp_c" else "ambient"
        checked = pint_adapter.validate_temperature(new_value, kind, field="new_value")
        parsed = _decimal(checked)
    else:
        raise unprocessable(f"field must be one of {', '.join(policy.READING_CORRECTABLE_FIELDS)}", field="field")

    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_reading_in_tx(t, reading_id)
        current_pour = _read_pour_in_tx(t, current["pour_id"])
        if current_pour["stage"] == "called_off":
            raise conflict("The pour is called off and takes no temperature reading correction")
        if current_pour["stage"] not in (*policy.PLACED_STAGES, "closed"):
            raise conflict(
                f"The pour is {current_pour['stage']}; a reading can be corrected only while its concrete is placed or the pour is closed"
            )
        locked = current_pour["stage"] == "closed"
        corrections_service.authorize(
            principal,
            _RECORD,
            entered_by=current.get("recorded_by"),
            locked=locked,
        )
        old_value = current.get(field)
        corrections_service.require_change(old_value, parsed)
        new_taken = parsed if field == "taken_at" else current["taken_at"]
        new_point = parsed if field == "point" else current["point"]
        placed_at = current_pour.get("placed_at")
        if field == "taken_at" and placed_at is not None and new_taken < placed_at:
            raise unprocessable(
                "new_value cannot be before the recorded concrete placement time",
                field="new_value",
            )
        if field in ("taken_at", "point"):
            collisions = t.read(
                "temperature_readings",
                {"pour_id": current["pour_id"], "taken_at": new_taken, "point": new_point},
            )
            if any(other["id"] != reading_id for other in collisions):
                raise unprocessable(
                    "A reading for this pour at this time and point is already recorded",
                    field="point",
                )
        repo.update_catching_unique(
            t,
            "temperature_readings",
            {field: parsed, "updated_at": now},
            {"id": reading_id},
            field="point",
            message="A reading for this pour at this time and point is already recorded",
        )
        entry_id = corrections_service.write_history(
            t,
            customer_id,
            _RECORD,
            reading_id,
            field,
            old_value,
            parsed,
            clean_reason,
            principal,
            now,
        )
        box.update(
            {
                "correction_id": entry_id,
                "reading_id": reading_id,
                "field": field,
                "old_value": repo.as_text(old_value),
                "new_value": repo.as_text(parsed),
                "reason": clean_reason,
                "changed_by": principal.user_id,
                "changed_at": clock.iso_datetime(now),
                "_locked": locked,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if box.get("_locked"):
        corrections_service.audit_locked(
            customer_id,
            principal,
            _RECORD,
            reading_id,
            field,
            box["old_value"],
            box["new_value"],
            clean_reason,
        )
    box.pop("_locked", None)
    return box
