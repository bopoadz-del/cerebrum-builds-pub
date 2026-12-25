from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import read_payload, require_fields, text_value, validate_fixed
from app.roles import require_role
from app.security import current_user
from app.services import correction_service

router = APIRouter()


@router.post("/owners/{owner_id}/corrections")
async def correct_owner(owner_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["field_name", "new_value", "reason"])
    validate_fixed(data, "field_name", ["name", "contact_email", "phone", "trn", "billing_address"])
    return correction_service.correct_owner(user, owner_id, data)


@router.post("/buildings/{building_id}/corrections")
async def correct_building(building_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["field_name", "new_value", "reason"])
    validate_fixed(data, "field_name", ["name", "code", "address", "units", "floors"])
    return correction_service.correct_building(user, building_id, data)


@router.post("/work-orders/{work_order_id}/corrections")
async def correct_work_order(work_order_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["field_name", "new_value", "reason"])
    validate_fixed(data, "field_name", ["title", "description", "priority", "reported_on", "work_order_no", "completion_note", "assigned_user_id", "assigned_contractor_id", "building_id"])
    return correction_service.correct_work_order(user, work_order_id, data)


@router.post("/invoices/{invoice_id}/corrections")
async def correct_invoice(invoice_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["field_name", "new_value", "reason"])
    validate_fixed(data, "field_name", ["invoice_no", "period_start", "period_end", "line_description", "line_amount", "owner_id", "building_id"])
    return correction_service.correct_invoice(user, invoice_id, data)
