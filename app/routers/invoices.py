from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import read_payload, require_fields
from app.roles import require_role
from app.security import current_user
from app.adapters import database_adapter as db
from app.services import invoice_service

router = APIRouter()


@router.post("/invoices")
async def create_invoice(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["owner_id", "building_id", "invoice_no", "period_start", "period_end", "line_description", "line_amount", "idempotency_key"])
    return invoice_service.create(user, data)


@router.get("/invoices")
def list_invoices(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        invoices = invoice_service.list_for_user(conn, user)
    return {"invoices": invoices, "count": len(invoices), "message": "invoices visible to the signed-in caller"}


@router.get("/invoices/{invoice_id}")
def read_invoice(invoice_id: str, request: Request):
    user = current_user(request)
    with db.connect() as conn:
        return invoice_service.read(conn, user, invoice_id)


@router.post("/invoices/{invoice_id}/issue")
def issue_invoice(invoice_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    return invoice_service.issue(user, invoice_id)


@router.post("/invoices/{invoice_id}/cancel")
async def cancel_invoice(invoice_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["reason"])
    return invoice_service.cancel(user, invoice_id, data)
