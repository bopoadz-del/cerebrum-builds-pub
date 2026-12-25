"""Maintenance schedules and services.

Schedules are per machine (the machine's class is kept on the schedule for the record) with
an engine-hours interval and/or a days interval. Due and overdue are computed when read from
the machine's recorded hour meter and the user's day in FLEET101_TIMEZONE; as_of_date is
optional and defaults to the user's today. A service needs its date and meter reading, both
required, and restarts the schedule. A machine in maintenance cannot be booked out.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, validation
from .errors import conflict, field_error, not_found
from .fleet import MACHINE_CLASSES
from .scope import Viewer, require_owner
from .timeutil import parse_date, today

router = APIRouter()


def _to_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def next_due_values(
    interval_hours: Any, interval_days: Any, last_service_date: Any, last_service_hour_meter: Any,
) -> tuple[str | None, Decimal | None]:
    next_date: str | None = None
    next_hour: Decimal | None = None
    if interval_days is not None:
        next_date = (parse_date(last_service_date) + __import__("datetime").timedelta(days=int(interval_days))).isoformat()
    if interval_hours is not None:
        next_hour = Decimal(str(last_service_hour_meter)) + Decimal(str(interval_hours))
    return next_date, next_hour


def compute_due(machine: dict[str, Any], schedule: dict[str, Any], as_of: date) -> dict[str, Any]:
    next_date_s, next_hour = next_due_values(
        schedule.get("interval_hours"), schedule.get("interval_days"),
        schedule["last_service_date"], schedule["last_service_hour_meter"],
    )
    current_hour = Decimal(str(machine.get("hour_meter") or 0))
    remaining_days: int | None = None
    remaining_hours: Decimal | None = None
    flags: set[str] = set()
    if next_date_s is not None:
        remaining_days = (date.fromisoformat(next_date_s) - as_of).days
        if remaining_days < 0:
            flags.add("overdue")
        elif remaining_days == 0:
            flags.add("due")
    if next_hour is not None:
        remaining_hours = next_hour - current_hour
        if remaining_hours < 0:
            flags.add("overdue")
        elif remaining_hours == 0:
            flags.add("due")
    status = "overdue" if "overdue" in flags else "due" if "due" in flags else "ok"
    return {
        "status": status,
        "next_due_date": next_date_s,
        "next_due_hour_meter": float(next_hour) if next_hour is not None else None,
        "remaining_days": remaining_days,
        "remaining_hours": float(remaining_hours) if remaining_hours is not None else None,
        "current_hour_meter": float(current_hour),
    }


def schedule_reply(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "machine_id": row["machine_id"], "machine_class": row.get("machine_class"),
        "interval_hours": float(row["interval_hours"]) if row.get("interval_hours") is not None else None,
        "interval_days": row.get("interval_days"),
        "last_service_date": row["last_service_date"],
        "last_service_hour_meter": float(row["last_service_hour_meter"]) if row.get("last_service_hour_meter") is not None else None,
        "ended": bool(row.get("ended")),
    }


@router.post("/maintenance-schedules")
def create_schedule(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    validation.require_fields(body, ["machine_id", "last_service_date", "last_service_hour_meter"])
    validation.at_least_one(body, ["interval_hours", "interval_days"], "give interval_hours and/or interval_days: at least one interval is required")
    machine_id = validation.parse_id(body.get("machine_id"), "machine_id")
    machine_class = validation.opt_fixed_set(body, "machine_class", MACHINE_CLASSES)
    interval_hours = None
    if validation.has(body, "interval_hours"):
        interval_hours = validation.need_decimal(body.get("interval_hours"), "interval_hours", places=2, positive=True)
    interval_days = validation.opt_int(body, "interval_days", minimum=1)
    last_date = parse_date(body.get("last_service_date"), "last_service_date")
    last_meter = validation.need_hours(body.get("last_service_hour_meter"), "last_service_hour_meter")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = tdb.get("machines", machine_id)
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        if machine_class is not None and machine_class != machine["machine_class"]:
            raise field_error("machine_class", "the schedule's class must match the machine's class")
        schedule_id = tdb.insert("maintenance_schedules", {
            "machine_id": machine_id, "machine_class": machine_class or machine["machine_class"],
            "interval_hours": interval_hours, "interval_days": interval_days,
            "last_service_date": last_date.isoformat(), "last_service_hour_meter": last_meter,
            "ended": False, "ended_at": None, "last_notice_key": None,
            "created_by": viewer.user_id, "created_at": now, "updated_at": now,
        })
        row = tdb.get("maintenance_schedules", schedule_id)
        tdb.add_version("maintenance_schedule", schedule_id, "created", viewer.user_id, now, new_value=schedule_reply(row))
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "maintenance_schedule.created", resource_type="maintenance_schedule",
              resource_id=schedule_id, details={"machine_id": machine_id, "interval_hours": interval_hours, "interval_days": interval_days})
    return {
        "id": row["id"], "machine_id": row["machine_id"], "machine_class": row["machine_class"],
        "interval_hours": float(row["interval_hours"]) if row.get("interval_hours") is not None else None,
        "interval_days": row.get("interval_days"), "last_service_date": row["last_service_date"],
        "last_service_hour_meter": float(row["last_service_hour_meter"]),
    }


@router.get("/maintenance-schedules")
def list_schedules(viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    tdb = db.tenant_db(viewer.tenant_id)
    rows = tdb.read("maintenance_schedules", {"ended": False}, order="id")
    machines = {m["id"]: m for m in tdb.read("machines")}
    as_of = today()
    schedules = []
    for row in rows:
        machine = machines.get(row["machine_id"])
        item = schedule_reply(row)
        if machine:
            item.update(compute_due(machine, row, as_of))
        services = tdb.read("maintenance_services", {"schedule_id": row["id"]}, order="-id")
        item["services"] = [{
            "id": svc["id"], "service_date": svc["service_date"], "meter_reading": float(svc["meter_reading"]),
            "note": svc.get("note"), "recorded_at": svc.get("recorded_at"),
        } for svc in services]
        schedules.append(item)
    return {"schedules": schedules, "count": len(schedules)}


@router.patch("/maintenance-schedules/{id}")
def patch_schedule(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    schedule_id = validation.parse_id(id, "id")
    fields = ("interval_hours", "interval_days", "last_service_date", "last_service_hour_meter")
    validation.at_least_one(body, fields, "give at least one schedule field to change")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        schedule = tdb.get("maintenance_schedules", schedule_id)
        if not schedule:
            raise not_found("maintenance schedule not found")
        if schedule.get("ended"):
            raise conflict("this maintenance schedule has ended", current_state=schedule_reply(schedule))
        updates: dict[str, Any] = {}
        if validation.has(body, "interval_hours"):
            updates["interval_hours"] = validation.need_decimal(body.get("interval_hours"), "interval_hours", places=2, positive=True)
        if validation.has(body, "interval_days"):
            updates["interval_days"] = validation.need_int(body.get("interval_days"), "interval_days", minimum=1)
        if validation.has(body, "last_service_date"):
            updates["last_service_date"] = parse_date(body.get("last_service_date"), "last_service_date").isoformat()
        if validation.has(body, "last_service_hour_meter"):
            updates["last_service_hour_meter"] = validation.need_hours(body.get("last_service_hour_meter"), "last_service_hour_meter")
        merged_hours = updates.get("interval_hours", schedule.get("interval_hours"))
        merged_days = updates.get("interval_days", schedule.get("interval_days"))
        if merged_hours is None and merged_days is None:
            raise field_error("interval_hours", "at least one interval (hours or days) must remain")
        updates["updated_at"] = now
        tdb.update_id("maintenance_schedules", schedule_id, updates)
        row = tdb.get("maintenance_schedules", schedule_id)
        tdb.add_version("maintenance_schedule", schedule_id, "updated", viewer.user_id, now,
                        old_value=schedule_reply(schedule), new_value=schedule_reply(row))
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "maintenance_schedule.changed", resource_type="maintenance_schedule",
              resource_id=schedule_id, details={"changed": sorted(k for k in updates if k != "updated_at")})
    return {
        "id": row["id"], "machine_id": row["machine_id"],
        "interval_hours": float(row["interval_hours"]) if row.get("interval_hours") is not None else None,
        "interval_days": row.get("interval_days"), "last_service_date": row["last_service_date"],
        "last_service_hour_meter": float(row["last_service_hour_meter"]),
    }


@router.delete("/maintenance-schedules/{id}")
def end_schedule(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    schedule_id = validation.parse_id(id, "id")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        schedule = tdb.get("maintenance_schedules", schedule_id)
        if not schedule:
            raise not_found("maintenance schedule not found")
        if schedule.get("ended"):
            raise conflict("this maintenance schedule has already ended", current_state=schedule_reply(schedule))
        tdb.update_id("maintenance_schedules", schedule_id, {"ended": True, "ended_at": now, "updated_at": now})
        tdb.add_version("maintenance_schedule", schedule_id, "ended", viewer.user_id, now,
                        old_value={"ended": False}, new_value={"ended": True})
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "maintenance_schedule.ended", resource_type="maintenance_schedule", resource_id=schedule_id)
    return {"id": schedule_id, "ended": True, "ended_at": now}


@router.get("/maintenance/due")
def due_items(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    raw = validation.query_or_none(request, "as_of_date")
    as_of = parse_date(raw, "as_of_date") if raw is not None else today()
    tdb = db.tenant_db(viewer.tenant_id)
    schedules = tdb.read("maintenance_schedules", {"ended": False}, order="id")
    machines = {m["id"]: m for m in tdb.read("machines")}
    items = []
    for schedule in schedules:
        machine = machines.get(schedule["machine_id"])
        if not machine or machine.get("deleted"):
            continue
        due = compute_due(machine, schedule, as_of)
        if due["status"] not in ("due", "overdue"):
            continue
        items.append({
            "schedule_id": schedule["id"], "machine_id": machine["id"], "fleet_ref": machine["fleet_ref"],
            "machine_class": machine["machine_class"],
            "interval_hours": float(schedule["interval_hours"]) if schedule.get("interval_hours") is not None else None,
            "interval_days": schedule.get("interval_days"),
            "last_service_date": schedule["last_service_date"],
            "last_service_hour_meter": float(schedule["last_service_hour_meter"]),
            **due,
        })
    return {"items": items, "count": len(items)}


@router.post("/maintenance-services")
def create_service(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    validation.require_fields(body, ["machine_id", "schedule_id", "service_date", "meter_reading"])
    machine_id = validation.parse_id(body.get("machine_id"), "machine_id")
    schedule_id = validation.parse_id(body.get("schedule_id"), "schedule_id")
    service_date = parse_date(body.get("service_date"), "service_date")
    meter_reading = validation.need_hours(body.get("meter_reading"), "meter_reading")
    note = validation.opt_str(body, "note", max_len=1000)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = tdb.get("machines", machine_id)
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        schedule = tdb.get("maintenance_schedules", schedule_id)
        if not schedule:
            raise not_found("maintenance schedule not found")
        if schedule.get("ended"):
            raise conflict("this maintenance schedule has ended", current_state=schedule_reply(schedule))
        if int(schedule["machine_id"]) != machine_id:
            raise field_error("schedule_id", "this schedule belongs to another machine")
        service_id = tdb.insert("maintenance_services", {
            "machine_id": machine_id, "schedule_id": schedule_id,
            "service_date": service_date.isoformat(), "meter_reading": meter_reading,
            "note": note, "recorded_by": viewer.user_id, "recorded_at": now, "created_at": now,
        })
        tdb.update_id("maintenance_schedules", schedule_id, {
            "last_service_date": service_date.isoformat(), "last_service_hour_meter": meter_reading,
            "last_notice_key": None, "updated_at": now,
        })
        tdb.update_id("machines", machine_id, {"hour_meter": meter_reading, "updated_at": now})
        tdb.add_version("maintenance_schedule", schedule_id, "service_recorded", viewer.user_id, now,
                        old_value={"last_service_date": schedule["last_service_date"], "last_service_hour_meter": str(schedule["last_service_hour_meter"])},
                        new_value={"last_service_date": service_date.isoformat(), "last_service_hour_meter": str(meter_reading)},
                        reason=note)
        tdb.add_version("maintenance_service", service_id, "created", viewer.user_id, now, new_value={
            "service_date": service_date.isoformat(), "meter_reading": str(meter_reading), "note": note,
        })
        updated = tdb.get("maintenance_schedules", schedule_id)
        tdb.bump_chat_version(now)
    next_date, next_hour = next_due_values(updated.get("interval_hours"), updated.get("interval_days"),
                                           updated["last_service_date"], updated["last_service_hour_meter"])
    audit_log(viewer.tenant_id, viewer.user_id, "maintenance_service.recorded", resource_type="maintenance_service",
              resource_id=service_id, details={"machine_id": machine_id, "schedule_id": schedule_id, "service_date": service_date.isoformat()})
    return {
        "id": service_id, "machine_id": machine_id, "schedule_id": schedule_id,
        "service_date": service_date.isoformat(), "meter_reading": float(meter_reading),
        "next_due_date": next_date, "next_due_hour_meter": float(next_hour) if next_hour is not None else None,
    }
