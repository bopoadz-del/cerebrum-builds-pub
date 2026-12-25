from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import ApiError, as_whole, read_payload, require_fields, text_value
from app.roles import require_role
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.services import contractor_service, owner_scope

router = APIRouter()


def _contractor_public(row: dict, user: dict) -> dict:
    redacted = owner_scope.redact_contractor(row, user)
    if set(redacted.keys()) == {"id", "name", "active"}:
        return redacted
    return {
        "id": row["id"], "name": row["name"], "contact_email": row["contact_email"],
        "phone": row.get("phone"), "trade_licence_no": row["trade_licence_no"],
        "active": bool(row.get("active")),
    }


@router.post("/contractors")
async def create_contractor(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "contact_email", "trade_licence_no", "idempotency_key"])
    return contractor_service.create_contractor(user, data)


@router.get("/contractors")
def list_contractors(request: Request):
    user = current_user(request)
    with db.connect() as conn:
        rows = owner_scope.visible_contractors(conn, user["tenant_id"], user)
        contractors = [_contractor_public(r, user) for r in rows]
    return {"contractors": contractors, "count": len(contractors), "message": "contractors visible to the signed-in caller"}


@router.get("/contractors/running-out")
async def running_out(request: Request):
    user = current_user(request)
    raw = request.query_params.get("within_days")
    if raw is None or str(raw).strip() == "":
        try:
            body = await read_payload(request)
            raw = body.get("within_days")
        except Exception:  # noqa: BLE001
            raw = None
    if raw is None or str(raw).strip() == "":
        raise ApiError(422, "within_days is required", field="within_days")
    within_days = as_whole(raw, "within_days", minimum=0)
    with db.connect() as conn:
        return contractor_service.running_out_for_user(conn, user, within_days)


@router.patch("/contractors/{contractor_id}")
async def update_contractor(contractor_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "contact_email", "trade_licence_no"])
    with db.transaction() as conn:
        response = contractor_service.update_contractor(conn, user, contractor_id, data)
        before = response.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "contractor.update", "contractor", contractor_id, before=before, after=response, category="change")
    return response


@router.delete("/contractors/{contractor_id}")
def delete_contractor(contractor_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    with db.transaction() as conn:
        response = contractor_service.delete_contractor(conn, user, contractor_id)
        before = response.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "contractor.close", "contractor", contractor_id, before={"active": bool(before.get("active")) if before else None}, after={"active": False}, category="change")
    return response


@router.post("/contractors/{contractor_id}/covers")
async def register_cover(contractor_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request, file_fields=("file",))
    require_fields(data, ["kind", "issuer", "number", "insured", "sum", "currency", "valid_from", "valid_to", "file", "idempotency_key"])
    return contractor_service.register_cover(user, contractor_id, data)


@router.get("/contractors/{contractor_id}/covers")
def list_covers(contractor_id: str, request: Request):
    user = current_user(request)
    with db.connect() as conn:
        return contractor_service.covers_for_contractor(conn, user, contractor_id)


@router.patch("/contractors/{contractor_id}/covers/{cover_id}")
async def update_cover(contractor_id: str, cover_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["kind", "issuer", "number", "insured", "sum", "currency", "valid_from", "valid_to"])
    with db.transaction() as conn:
        response = contractor_service.update_cover(conn, user, contractor_id, cover_id, data)
        before = response.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "contractor_cover.update", "contractor_cover", cover_id, before=before, after=response, category="change")
    return response


@router.delete("/contractors/{contractor_id}/covers/{cover_id}")
def delete_cover(contractor_id: str, cover_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    with db.transaction() as conn:
        response = contractor_service.delete_cover(conn, user, contractor_id, cover_id)
        before = response.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "contractor_cover.close", "contractor_cover", cover_id, before={"active": bool(before.get("active")) if before else None}, after={"active": False}, category="change")
    return response


@router.post("/contractors/{contractor_id}/covers/{cover_id}/corrections")
async def correct_cover(contractor_id: str, cover_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request, file_fields=("file",))
    require_fields(data, ["field_name", "new_value", "reason"])
    with db.transaction() as conn:
        response = contractor_service.correct_cover(conn, user, contractor_id, cover_id, data)
        before = response.pop("_before", None)
    log_event(
        user["tenant_id"], user["id"], "contractor_cover.correction", "contractor_cover", cover_id,
        before={"field": response["field_name"], "old_value": response["old_value"]},
        after={"field": response["field_name"], "new_value": response["new_value"]},
        reason=text_value(data, "reason"), category="correction",
    )
    return response


@router.post("/contractors/{contractor_id}/required-covers")
async def add_required_cover(contractor_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["kind", "min_sum", "currency", "idempotency_key"])
    return contractor_service.add_required_cover(user, contractor_id, data)


@router.post("/contractors/{contractor_id}/covers/{cover_id}/withdraw")
async def withdraw_cover(contractor_id: str, cover_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["reason", "from_day"])
    with db.transaction() as conn:
        response = contractor_service.withdraw_cover(conn, user, contractor_id, cover_id, data)
        before = response.pop("_before", None)
    log_event(
        user["tenant_id"], user["id"], "contractor_cover.withdraw", "contractor_cover", cover_id,
        before={"status": before.get("withdrawn_from") if before else None}, after=response,
        reason=text_value(data, "reason"), category="change",
    )
    return response
