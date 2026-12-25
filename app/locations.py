"""Machine location routes.

A location is written when a booking departs (site), is checked in (yard) or when the owner
sets it directly. A workshop move puts the machine in maintenance. The full history is kept
with who set it and when. Reads are viewer-scoped: the owner sees all, a renter only the
location of a machine on their own accepted (open) contract, anything else 404.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from . import auth, db, scope, validation
from .errors import conflict, not_found
from .scope import Viewer, require_owner

router = APIRouter()

LOCATION_TYPES = ("yard", "site", "workshop")


def location_reply(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "machine_id": row["machine_id"], "location_type": row["location_type"],
        "site_name": row["site_name"], "note": row.get("note"), "set_by": row["set_by"],
        "recorded_at": row["recorded_at"],
    }


def record_location(
    tdb: db.TenantDB,
    machine: dict[str, Any],
    location_type: str,
    site_name: str,
    note: str | None,
    set_by: str,
    recorded_at: str,
) -> dict[str, Any]:
    """Write one location row (inside the caller's transaction) and move the machine's status."""
    location_id = tdb.insert("locations", {
        "machine_id": machine["id"], "location_type": location_type, "site_name": site_name,
        "note": note, "set_by": set_by, "recorded_at": recorded_at, "created_at": recorded_at,
    })
    new_status = machine["status"]
    if location_type == "workshop" and machine["status"] not in ("retired", "on_hire"):
        new_status = "in_maintenance"
    elif location_type in ("yard", "site") and machine["status"] == "in_maintenance":
        new_status = "available"
    if new_status != machine["status"]:
        tdb.update_id("machines", machine["id"], {"status": new_status, "updated_at": recorded_at})
        tdb.add_version("machine", machine["id"], "status_changed", set_by, recorded_at,
                        old_value={"status": machine["status"]}, new_value={"status": new_status})
    row = tdb.get("locations", location_id)
    return row


@router.post("/machines/{id}/locations")
def create_location(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "locations.manage")
    machine_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["location_type", "site_name"])
    location_type = validation.fixed_set(body.get("location_type"), "location_type", LOCATION_TYPES)
    site_name = validation.need_str(body.get("site_name"), "site_name", max_len=200)
    note = validation.opt_str(body, "note", max_len=1000)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = tdb.get("machines", machine_id)
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        if machine["status"] == "retired":
            raise conflict("a retired machine takes no new work", current_state={"id": machine_id, "status": "retired"})
        row = record_location(tdb, machine, location_type, site_name, note, viewer.user_id, now)
        tdb.add_version("location", row["id"], "created", viewer.user_id, now, new_value=location_reply(row))
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "location.recorded", resource_type="location", resource_id=row["id"],
              details={"machine_id": machine_id, "location_type": location_type, "site_name": site_name})
    return {
        "id": row["id"], "machine_id": row["machine_id"], "location_type": row["location_type"],
        "site_name": row["site_name"], "set_by": row["set_by"], "recorded_at": row["recorded_at"],
    }


@router.get("/machines/{id}/locations")
def list_locations(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    machine_id = validation.parse_id(id, "id")
    tdb = db.tenant_db(viewer.tenant_id)
    scope.require_machine_for_location(tdb, viewer, machine_id)
    rows = tdb.read("locations", {"machine_id": machine_id}, order="-id")
    locations = [location_reply(r) for r in rows]
    return {"locations": locations, "count": len(locations)}


@router.get("/machines/{id}/location")
def current_location(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    machine_id = validation.parse_id(id, "id")
    tdb = db.tenant_db(viewer.tenant_id)
    machine = scope.require_machine_for_location(tdb, viewer, machine_id)
    rows = tdb.read("locations", {"machine_id": machine_id}, order="-id", limit=1)
    if not rows:
        # A machine with no location entry yet stands in its home yard, set when the register entry was made.
        return {
            "machine_id": machine["id"], "location_type": "yard",
            "site_name": machine["home_yard"], "set_by": machine.get("created_by") or "",
            "recorded_at": machine.get("created_at"),
        }
    row = rows[0]
    return {
        "machine_id": row["machine_id"], "location_type": row["location_type"],
        "site_name": row["site_name"], "set_by": row["set_by"], "recorded_at": row["recorded_at"],
    }
