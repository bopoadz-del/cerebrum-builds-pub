"""Hire agreements with an availability check that refuses double-booking."""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict

from app import store, tenancy
from app.actions._support import refusal, success

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "hire_agreements_booking"
ENTITY = "hire_agreements_booking"
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}


def _date(value):
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _overlaps(new_start, new_end, row) -> bool:
    old_start = _date(row.get("hire_start"))
    old_end = _date(row.get("hire_end"))
    if not all((new_start, new_end, old_start, old_end)):
        return False
    return new_start <= old_end and old_start <= new_end


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    start = _date(data.get("hire_start"))
    end = _date(data.get("hire_end"))
    if start and end and end < start:
        return refusal(CAPABILITY_ID, "hire_end cannot precede hire_start",
                       field="hire_end", reason="invalid_range")
    machine = str(data.get("machine_id") or "")
    tenant = tenancy.current_tenant() or tenancy.DEFAULT_TENANT
    if machine:
        for row in store.list_all(ENTITY, tenant_id=tenant):
            if str(row.get("machine_id") or "") == machine and row.get("status") != "closed" and _overlaps(start, end, row):
                return refusal(
                    CAPABILITY_ID,
                    f"machine {machine} is already booked over those dates",
                    field="machine_id", reason="not_allowed",
                )
    extension = int(data.get("extension_days") or 0)
    extended_end = (end + _dt.timedelta(days=extension)) if (end and extension) else end
    return success(
        CAPABILITY_ID, data,
        hire_start=start.isoformat() if start else data.get("hire_start"),
        hire_end=end.isoformat() if end else data.get("hire_end"),
        extended_end=extended_end.isoformat() if extended_end else None,
        available=True,
        hire_type=data.get("hire_type") or "dry",
    )
