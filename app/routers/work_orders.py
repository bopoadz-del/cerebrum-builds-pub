from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import read_payload, require_fields
from app.roles import require_role
from app.security import current_user
from app.adapters import database_adapter as db
from app.services import work_order_service

router = APIRouter()


@router.post("/work-orders")
async def create_work_order(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["building_id", "work_order_no", "title", "description", "priority", "reported_on", "idempotency_key"])
    return work_order_service.create(user, data)


@router.get("/work-orders")
def list_work_orders(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        work_orders = work_order_service.list_for_user(conn, user)
    return {"work_orders": work_orders, "count": len(work_orders), "message": "work orders visible to the signed-in caller"}


@router.get("/work-orders/{work_order_id}")
def read_work_order(work_order_id: str, request: Request):
    user = current_user(request)
    with db.connect() as conn:
        return work_order_service.read(conn, user, work_order_id)


@router.post("/work-orders/{work_order_id}/assign-technician")
async def assign_technician(work_order_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["user_id"])
    return work_order_service.assign_technician(user, work_order_id, data)


@router.post("/work-orders/{work_order_id}/assign-contractor")
async def assign_contractor(work_order_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["contractor_id"])
    return work_order_service.assign_contractor(user, work_order_id, data)


@router.post("/work-orders/{work_order_id}/photos")
async def upload_photo(work_order_id: str, request: Request):
    user = current_user(request)
    data = await read_payload(request, file_fields=("file",))
    require_fields(data, ["kind", "file"])
    return work_order_service.upload_photo(user, work_order_id, data)


@router.post("/work-orders/{work_order_id}/complete")
async def complete_work_order(work_order_id: str, request: Request):
    user = current_user(request)
    data = await read_payload(request, file_fields=("file",))
    require_fields(data, ["completion_note", "file"])
    return work_order_service.complete(user, work_order_id, data)


@router.post("/work-orders/{work_order_id}/transition")
async def transition_work_order(work_order_id: str, request: Request):
    user = current_user(request)
    data = await read_payload(request)
    require_fields(data, ["event"])
    return work_order_service.transition(user, work_order_id, data)
