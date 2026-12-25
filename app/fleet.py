"""Machine register routes: create, read, list, change, retire and soft-remove.

Machines are the owner's register. A renter sees only machines named on one of their own
contracts; anything else answers 404. fleet_ref is unique per tenant and refused by field.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, scope, validation
from .errors import conflict, field_error, not_found
from .scope import Viewer, require_owner

router = APIRouter()

MACHINE_CLASSES = ("excavator", "road_sweeper", "bobcat", "forklift", "plate_compactor", "roller_compactor", "power_generator")
MACHINE_STATUSES = ("available", "on_hire", "in_maintenance", "retired")
EXCAVATOR_SIZES = (Decimal("3"), Decimal("5"), Decimal("8"), Decimal("10"))


def check_size(machine_class: str, size: Decimal) -> None:
    if machine_class == "excavator" and size not in EXCAVATOR_SIZES:
        raise field_error("size_tonnes", "an excavator size must be one of 3, 5, 8 or 10 tonnes")
    if size <= 0:
        raise field_error("size_tonnes", "must be greater than zero")


def machine_reply(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "fleet_ref": row["fleet_ref"], "machine_class": row["machine_class"],
        "size_tonnes": float(row["size_tonnes"]) if row["size_tonnes"] is not None else None,
        "hour_meter": float(row["hour_meter"]) if row["hour_meter"] is not None else None,
        "status": row["status"], "home_yard": row["home_yard"],
    }


def _get_live(tdb: db.TenantDB, machine_id: int) -> dict[str, Any]:
    machine = tdb.get("machines", machine_id)
    if not machine or machine.get("deleted"):
        raise not_found("machine not found")
    return machine


@router.post("/machines")
def create_machine(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    validation.require_fields(body, ["fleet_ref", "machine_class", "size_tonnes", "hour_meter", "home_yard"])
    fleet_ref = validation.need_str(body.get("fleet_ref"), "fleet_ref", max_len=60)
    machine_class = validation.fixed_set(body.get("machine_class"), "machine_class", MACHINE_CLASSES)
    size = validation.need_decimal(body.get("size_tonnes"), "size_tonnes", places=2, positive=True)
    check_size(machine_class, size)
    hour_meter = validation.need_hours(body.get("hour_meter"), "hour_meter")
    home_yard = validation.need_str(body.get("home_yard"), "home_yard", max_len=200)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        if tdb.count("machines", {"fleet_ref": fleet_ref}) > 0:
            raise field_error("fleet_ref", "a machine with this fleet reference already exists")
        machine_id = tdb.insert("machines", {
            "fleet_ref": fleet_ref, "machine_class": machine_class, "size_tonnes": size,
            "hour_meter": hour_meter, "home_yard": home_yard, "status": "available",
            "retired_at": None, "retired_reason": None, "deleted": False, "deleted_at": None,
            "created_by": viewer.user_id, "created_at": now, "updated_at": now,
        })
        row = tdb.get("machines", machine_id)
        tdb.add_version("machine", machine_id, "created", viewer.user_id, now, new_value={
            "fleet_ref": fleet_ref, "machine_class": machine_class, "size_tonnes": str(size),
            "hour_meter": str(hour_meter), "home_yard": home_yard, "status": "available",
        })
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "machine.created", resource_type="machine", resource_id=machine_id,
              details={"fleet_ref": fleet_ref, "machine_class": machine_class})
    return machine_reply(row)


@router.get("/machines/{id}")
def read_machine(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    machine_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "fleet.read")
    tdb = db.tenant_db(viewer.tenant_id)
    row = scope.require_machine_view(tdb, viewer, machine_id)
    return machine_reply(row)


@router.get("/machines")
def list_machines(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    scope.require_any(viewer, "fleet.read")
    machine_class = validation.query_or_none(request, "machine_class")
    status = validation.query_or_none(request, "status")
    if machine_class is not None:
        validation.fixed_set(machine_class, "machine_class", MACHINE_CLASSES)
    if status is not None:
        validation.fixed_set(status, "status", MACHINE_STATUSES)
    tdb = db.tenant_db(viewer.tenant_id)
    where: dict[str, Any] = {"deleted": False}
    if machine_class is not None:
        where["machine_class"] = machine_class
    if status is not None:
        where["status"] = status
    if viewer.is_owner:
        rows = tdb.read("machines", where, order="fleet_ref")
    else:
        visible = scope.renter_contract_machine_ids(tdb, viewer)
        if not visible:
            return {"machines": [], "count": 0}
        where["id"] = {"in": sorted(visible)}
        rows = tdb.read("machines", where, order="fleet_ref")
    machines = [machine_reply(r) for r in rows]
    return {"machines": machines, "count": len(machines)}


@router.patch("/machines/{id}")
def patch_machine(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    machine_id = validation.parse_id(id, "id")
    fields = ("fleet_ref", "machine_class", "size_tonnes", "hour_meter", "home_yard")
    validation.at_least_one(body, fields, "give at least one machine field to change")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = _get_live(tdb, machine_id)
        if machine["status"] == "retired":
            raise conflict("a retired machine takes no new work; correct it with a recorded correction",
                           current_state=machine_reply(machine))
        updates: dict[str, Any] = {}
        if validation.has(body, "fleet_ref"):
            new_ref = validation.need_str(body.get("fleet_ref"), "fleet_ref", max_len=60)
            for other in tdb.read("machines", {"fleet_ref": new_ref}):
                if other["id"] != machine_id:
                    raise field_error("fleet_ref", "another machine already has this fleet reference")
            updates["fleet_ref"] = new_ref
        new_class = machine["machine_class"]
        if validation.has(body, "machine_class"):
            new_class = validation.fixed_set(body.get("machine_class"), "machine_class", MACHINE_CLASSES)
            updates["machine_class"] = new_class
        new_size = machine["size_tonnes"]
        if validation.has(body, "size_tonnes"):
            new_size = validation.need_decimal(body.get("size_tonnes"), "size_tonnes", places=2, positive=True)
            updates["size_tonnes"] = new_size
        check_size(new_class, new_size)
        if validation.has(body, "hour_meter"):
            updates["hour_meter"] = validation.need_hours(body.get("hour_meter"), "hour_meter")
        if validation.has(body, "home_yard"):
            updates["home_yard"] = validation.need_str(body.get("home_yard"), "home_yard", max_len=200)
        updates["updated_at"] = now
        tdb.update_id("machines", machine_id, updates)
        row = tdb.get("machines", machine_id)
        old = {k: str(machine.get(k)) if machine.get(k) is not None else None for k in updates if k != "updated_at"}
        new = {k: str(row.get(k)) if row.get(k) is not None else None for k in updates if k != "updated_at"}
        tdb.add_version("machine", machine_id, "updated", viewer.user_id, now, old_value=old, new_value=new)
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "machine.changed", resource_type="machine", resource_id=machine_id,
              details={"changed": sorted(k for k in updates if k != "updated_at")})
    return machine_reply(row)


@router.post("/machines/{id}/retire")
def retire_machine(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    machine_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = _get_live(tdb, machine_id)
        if machine["status"] == "retired":
            raise conflict("this machine is already retired", current_state=machine_reply(machine))
        if machine["status"] == "on_hire":
            raise conflict("a machine on hire cannot be retired; check it in first", current_state=machine_reply(machine))
        tdb.update_id("machines", machine_id, {"status": "retired", "retired_at": now, "retired_reason": reason, "updated_at": now})
        tdb.add_version("machine", machine_id, "retired", viewer.user_id, now,
                        old_value={"status": machine["status"]}, new_value={"status": "retired"}, reason=reason)
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "machine.retired", resource_type="machine", resource_id=machine_id,
              details={"reason": reason})
    return {"id": machine_id, "status": "retired", "retired_at": now}


@router.delete("/machines/{id}")
def delete_machine(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    machine_id = validation.parse_id(id, "id")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = _get_live(tdb, machine_id)
        tdb.update_id("machines", machine_id, {"deleted": True, "deleted_at": now, "updated_at": now})
        tdb.add_version("machine", machine_id, "removed", viewer.user_id, now,
                        old_value={"deleted": False}, new_value={"deleted": True})
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "machine.removed", resource_type="machine", resource_id=machine_id,
              details={"fleet_ref": machine["fleet_ref"]})
    return {"id": machine_id, "deleted": True}
