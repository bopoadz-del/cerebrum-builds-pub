from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app import schema
from app.errors import ApiError, as_date, as_whole, read_payload, require_fields, text_value
from app.roles import require_role
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.services import owner_scope

router = APIRouter()


def _email(value: Any, field: str = "contact_email") -> str:
    email = str(value or "").strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise ApiError(422, f"{field} must be a valid e-mail address", field=field)
    return email


def _owner_public(row: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    redacted = owner_scope.redact_owner(row, user)
    if set(redacted.keys()) == {"id", "name", "active"}:
        return {"id": row["id"], "name": row["name"], "active": bool(row.get("active"))}
    return {
        "id": row["id"], "name": row["name"], "contact_email": row["contact_email"],
        "phone": row.get("phone"), "trn": row.get("trn"),
        "billing_address": row.get("billing_address"), "active": bool(row.get("active")),
    }


@router.post("/owners")
async def create_owner(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "contact_email", "idempotency_key"])
    name = text_value(data, "name")
    email = _email(data.get("contact_email"))
    phone = text_value(data, "phone")
    trn = text_value(data, "trn")
    address = text_value(data, "billing_address")
    key = text_value(data, "idempotency_key")
    tenant = user["tenant_id"]

    def fn(conn):
        owner_id = db.new_id("owner")
        now = db.now_iso()
        conn.execute(schema.owners.insert().values(
            id=owner_id, tenant_id=tenant, name=name, contact_email=email,
            phone=phone, trn=trn, billing_address=address, active=True,
            created_at=now, updated_at=now, created_by=user["id"],
        ))
        return {
            "id": owner_id, "name": name, "contact_email": email, "phone": phone,
            "trn": trn, "billing_address": address, "message": "owner created",
        }

    resp, created = db.idempotent_tx(tenant, "POST /owners", key, fn)
    if created:
        log_event(tenant, user["id"], "owner.create", "owner", resp["id"], after=resp, category="create")
    return resp


@router.get("/owners")
def list_owners(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        rows = owner_scope.visible_owners(conn, user["tenant_id"], user)
        owners = [_owner_public(r, user) for r in rows]
    return {"owners": owners, "count": len(owners), "message": "owners visible to the signed-in caller"}


@router.patch("/owners/{owner_id}")
async def update_owner(owner_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "contact_email"])
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant, schema.owners.c.id == owner_id)))
        if row is None:
            raise ApiError(404, "owner not found")
        name = text_value(data, "name")
        email = _email(data.get("contact_email"))
        phone = data.get("phone") if "phone" in data else row.get("phone")
        trn = data.get("trn") if "trn" in data else row.get("trn")
        address = data.get("billing_address") if "billing_address" in data else row.get("billing_address")
        now = db.now_iso()
        conn.execute(schema.owners.update().where(schema.owners.c.id == owner_id).values(
            name=name, contact_email=email, phone=phone, trn=trn,
            billing_address=address, updated_at=now,
        ))
        before = {k: row.get(k) for k in ("name", "contact_email", "phone", "trn", "billing_address")}
        response = {
            "id": owner_id, "name": name, "contact_email": email, "phone": phone,
            "trn": trn, "billing_address": address, "message": "owner updated; history kept",
        }
    log_event(tenant, user["id"], "owner.update", "owner", owner_id, before=before, after=response, category="change")
    return response


@router.delete("/owners/{owner_id}")
def delete_owner(owner_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant, schema.owners.c.id == owner_id)))
        if row is None:
            raise ApiError(404, "owner not found")
        conn.execute(schema.owners.update().where(schema.owners.c.id == owner_id).values(active=False, updated_at=db.now_iso()))
    response = {"deleted": True, "owner_id": owner_id, "message": "owner soft-closed; history and records kept"}
    log_event(tenant, user["id"], "owner.close", "owner", owner_id, before={"active": bool(row.get("active"))}, after={"active": False}, category="change")
    return response


def _building_public(row: dict[str, Any], owner_name: str | None = None, conn=None) -> dict[str, Any]:
    out = {
        "id": row["id"], "owner_id": row["owner_id"], "owner_name": owner_name,
        "name": row["name"], "code": row["code"], "address": row["address"],
        "units": row.get("units"), "floors": row.get("floors"),
        "active": bool(row.get("active")),
    }
    return out


@router.post("/buildings")
async def create_building(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["owner_id", "name", "code", "address", "idempotency_key"])
    tenant = user["tenant_id"]
    owner_id = text_value(data, "owner_id")
    name = text_value(data, "name")
    code = text_value(data, "code")
    address = text_value(data, "address")
    units = data.get("units")
    floors = data.get("floors")
    units = None if units in (None, "") else as_whole(units, "units", minimum=0)
    floors = None if floors in (None, "") else as_whole(floors, "floors", minimum=0)
    key = text_value(data, "idempotency_key")

    def fn(conn):
        owner = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant, schema.owners.c.id == owner_id)))
        if owner is None:
            raise ApiError(404, "owner not found")
        if not owner.get("active"):
            raise ApiError(409, "this owner is closed and cannot take a new building")
        existing = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.code == code)))
        if existing:
            raise ApiError(422, "another building of this customer already has this code", field="code")
        building_id = db.new_id("bldg")
        now = db.now_iso()
        conn.execute(schema.buildings.insert().values(
            id=building_id, tenant_id=tenant, owner_id=owner_id, name=name, code=code,
            address=address, units=units, floors=floors, active=True,
            created_at=now, updated_at=now, created_by=user["id"],
        ))
        return {
            "id": building_id, "owner_id": owner_id, "owner_name": owner["name"],
            "name": name, "code": code, "address": address, "units": units,
            "floors": floors, "message": "building created",
        }

    resp, created = db.idempotent_tx(tenant, "POST /buildings", key, fn)
    if created:
        log_event(tenant, user["id"], "building.create", "building", resp["id"], after=resp, category="create")
    return resp


@router.get("/buildings")
def list_buildings(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        rows = owner_scope.visible_buildings(conn, user["tenant_id"], user)
        owners = {o["id"]: o for o in db.rows(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == user["tenant_id"])))}
        buildings = [_building_public(r, owners.get(r["owner_id"], {}).get("name")) for r in rows]
    return {"buildings": buildings, "count": len(buildings), "message": "buildings visible to the signed-in caller"}


@router.get("/buildings/{building_id}")
def read_building(building_id: str, request: Request):
    user = current_user(request)
    tenant = user["tenant_id"]
    with db.connect() as conn:
        row = owner_scope.require_building(conn, tenant, user, building_id)
        owner = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant, schema.owners.c.id == row["owner_id"])))
        assets = db.rows(conn.execute(schema.assets.select().where(schema.assets.c.tenant_id == tenant, schema.assets.c.building_id == building_id, schema.assets.c.active.is_(True)).order_by(schema.assets.c.name)))
    out = _building_public(row, owner["name"] if owner else None)
    out.pop("active", None)
    out["assets"] = [
        {"id": a["id"], "building_id": a["building_id"], "name": a["name"], "kind": a["kind"], "serial": a.get("serial"), "installed_on": a.get("installed_on")}
        for a in assets
    ]
    out["message"] = "building"
    return out


@router.patch("/buildings/{building_id}")
async def update_building(building_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "code", "address"])
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == building_id)))
        if row is None:
            raise ApiError(404, "building not found")
        name = text_value(data, "name")
        code = text_value(data, "code")
        address = text_value(data, "address")
        units = data.get("units") if "units" in data else row.get("units")
        floors = data.get("floors") if "floors" in data else row.get("floors")
        units = None if units in (None, "") else as_whole(units, "units", minimum=0)
        floors = None if floors in (None, "") else as_whole(floors, "floors", minimum=0)
        other = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.code == code, schema.buildings.c.id != building_id)))
        if other:
            raise ApiError(422, "another building of this customer already has this code", field="code")
        now = db.now_iso()
        conn.execute(schema.buildings.update().where(schema.buildings.c.id == building_id).values(
            name=name, code=code, address=address, units=units, floors=floors, updated_at=now,
        ))
        before = {k: row.get(k) for k in ("name", "code", "address", "units", "floors")}
        response = {
            "id": building_id, "owner_id": row["owner_id"], "name": name, "code": code,
            "address": address, "units": units, "floors": floors, "message": "building updated; history kept",
        }
    log_event(tenant, user["id"], "building.update", "building", building_id, before=before, after=response, category="change")
    return response


@router.delete("/buildings/{building_id}")
def delete_building(building_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == building_id)))
        if row is None:
            raise ApiError(404, "building not found")
        conn.execute(schema.buildings.update().where(schema.buildings.c.id == building_id).values(active=False, updated_at=db.now_iso()))
    response = {"deleted": True, "building_id": building_id, "message": "building soft-closed; history and records kept"}
    log_event(tenant, user["id"], "building.close", "building", building_id, before={"active": bool(row.get("active"))}, after={"active": False}, category="change")
    return response


@router.post("/assets")
async def create_asset(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["building_id", "name", "kind", "idempotency_key"])
    tenant = user["tenant_id"]
    building_id = text_value(data, "building_id")
    name = text_value(data, "name")
    kind = text_value(data, "kind")
    serial = text_value(data, "serial")
    installed_raw = data.get("installed_on")
    installed_on = as_date(installed_raw, "installed_on").isoformat() if installed_raw not in (None, "") else None
    key = text_value(data, "idempotency_key")

    def fn(conn):
        building = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == building_id)))
        if building is None:
            raise ApiError(404, "building not found")
        if not building.get("active"):
            raise ApiError(409, "this building is closed")
        asset_id = db.new_id("asset")
        now = db.now_iso()
        conn.execute(schema.assets.insert().values(
            id=asset_id, tenant_id=tenant, building_id=building_id, name=name, kind=kind,
            serial=serial, installed_on=installed_on, active=True, created_at=now,
            updated_at=now, created_by=user["id"],
        ))
        return {
            "id": asset_id, "building_id": building_id, "name": name, "kind": kind,
            "serial": serial, "installed_on": installed_on, "message": "asset created",
        }

    resp, created = db.idempotent_tx(tenant, "POST /assets", key, fn)
    if created:
        log_event(tenant, user["id"], "asset.create", "asset", resp["id"], after=resp, category="create")
    return resp


@router.patch("/assets/{asset_id}")
async def update_asset(asset_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "kind"])
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.assets.select().where(schema.assets.c.tenant_id == tenant, schema.assets.c.id == asset_id)))
        if row is None:
            raise ApiError(404, "asset not found")
        name = text_value(data, "name")
        kind = text_value(data, "kind")
        serial = data.get("serial") if "serial" in data else row.get("serial")
        if "installed_on" in data:
            installed_raw = data.get("installed_on")
            installed_on = as_date(installed_raw, "installed_on").isoformat() if installed_raw not in (None, "") else None
        else:
            installed_on = row.get("installed_on")
        now = db.now_iso()
        conn.execute(schema.assets.update().where(schema.assets.c.id == asset_id).values(
            name=name, kind=kind, serial=serial, installed_on=installed_on, updated_at=now,
        ))
        before = {k: row.get(k) for k in ("name", "kind", "serial", "installed_on")}
        response = {
            "id": asset_id, "building_id": row["building_id"], "name": name, "kind": kind,
            "serial": serial, "installed_on": installed_on, "message": "asset updated; history kept",
        }
    log_event(tenant, user["id"], "asset.update", "asset", asset_id, before=before, after=response, category="change")
    return response


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.assets.select().where(schema.assets.c.tenant_id == tenant, schema.assets.c.id == asset_id)))
        if row is None:
            raise ApiError(404, "asset not found")
        conn.execute(schema.assets.update().where(schema.assets.c.id == asset_id).values(active=False, updated_at=db.now_iso()))
    response = {"deleted": True, "asset_id": asset_id, "message": "asset soft-closed; history kept"}
    log_event(tenant, user["id"], "asset.close", "asset", asset_id, before={"active": bool(row.get("active"))}, after={"active": False}, category="change")
    return response
