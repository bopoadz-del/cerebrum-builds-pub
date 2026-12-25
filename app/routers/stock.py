from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import read_payload, require_fields
from app.roles import require_role
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.services import stock_service

router = APIRouter()


@router.post("/parts")
async def create_part(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["code", "name", "unit", "idempotency_key"])
    return stock_service.create_part(user, data)


@router.get("/parts")
def list_parts(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        rows = stock_service.list_parts(conn, user["tenant_id"])
    parts = [{"id": r["id"], "code": r["code"], "name": r["name"], "unit": r["unit"], "active": bool(r.get("active"))} for r in rows]
    return {"parts": parts, "count": len(parts), "message": "spare-part catalogue"}


@router.patch("/parts/{part_id}")
async def update_part(part_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["code", "name", "unit"])
    with db.transaction() as conn:
        response = stock_service.update_part(conn, user, part_id, data)
        before = response.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "part.update", "part", part_id, before=before, after=response, category="change")
    return response


@router.delete("/parts/{part_id}")
def delete_part(part_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    tenant = user["tenant_id"]
    with db.transaction() as conn:
        row = db.first(conn.execute(__import__("app.schema", fromlist=["parts"]).parts.select().where(__import__("app.schema", fromlist=["parts"]).parts.c.tenant_id == tenant, __import__("app.schema", fromlist=["parts"]).parts.c.id == part_id)))
        if row is None:
            from app.errors import ApiError
            raise ApiError(404, "part not found")
        from app import schema
        conn.execute(schema.parts.update().where(schema.parts.c.id == part_id).values(active=False, updated_at=db.now_iso()))
    response = {"deleted": True, "part_id": part_id, "message": "part soft-closed; movement history kept"}
    log_event(tenant, user["id"], "part.close", "part", part_id, before={"active": bool(row.get("active"))}, after={"active": False}, category="change")
    return response


@router.post("/stores")
async def create_store(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "code", "idempotency_key"])
    return stock_service.create_store(user, data)


@router.get("/stores")
def list_stores(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        rows = stock_service.list_stores(conn, user["tenant_id"])
    stores = [{"id": r["id"], "name": r["name"], "code": r["code"], "active": bool(r.get("active"))} for r in rows]
    return {"stores": stores, "count": len(stores), "message": "stock stores"}


@router.patch("/stores/{store_id}")
async def update_store(store_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "code"])
    with db.transaction() as conn:
        response = stock_service.update_store(conn, user, store_id, data)
        before = response.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "store.update", "store", store_id, before=before, after=response, category="change")
    return response


@router.delete("/stores/{store_id}")
def delete_store(store_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    tenant = user["tenant_id"]
    from app import schema
    from app.errors import ApiError
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant, schema.stores.c.id == store_id)))
        if row is None:
            raise ApiError(404, "store not found")
        conn.execute(schema.stores.update().where(schema.stores.c.id == store_id).values(active=False, updated_at=db.now_iso()))
    response = {"deleted": True, "store_id": store_id, "message": "store soft-closed; stock history kept"}
    log_event(tenant, user["id"], "store.close", "store", store_id, before={"active": bool(row.get("active"))}, after={"active": False}, category="change")
    return response


@router.post("/stock/levels")
async def set_stock_level(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["part_id", "store_id", "on_hand", "reorder_point", "safety_stock", "idempotency_key"])
    return stock_service.set_level(user, data)


@router.post("/stock/issues")
async def issue_stock(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["part_id", "store_id", "work_order_id", "quantity", "idempotency_key"])
    return stock_service.issue(user, data)


@router.post("/stock/returns")
async def return_stock(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["part_id", "store_id", "work_order_id", "quantity", "idempotency_key"])
    return stock_service.give_back(user, data)


@router.post("/stock/adjustments")
async def adjust_stock(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["part_id", "store_id", "adjustment", "reason", "idempotency_key"])
    return stock_service.adjust(user, data)


@router.get("/stock/position")
def stock_position(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        result = stock_service.position(conn, user["tenant_id"], user)
    result["message"] = "stock position; low, below-zero, count-difference and no-movement rows are named"
    return result
