from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import ApiError, read_payload, require_fields
from app.roles import require_role
from app.security import current_user
from app.adapters import database_adapter as db
from app.services import budget_service, import_service

router = APIRouter()

_COST_COLUMNS = ["building_column", "cost_code_column", "period_column", "amount_column", "currency_column"]


@router.post("/imports/mappings")
async def create_mapping(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["name", "source", "building_column", "cost_code_column", "period_column", "amount_column", "currency_column", "idempotency_key"])
    return import_service.create_mapping(user, data)


@router.get("/imports/mappings")
def list_mappings(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    with db.connect() as conn:
        mappings = import_service.list_mappings(conn, user["tenant_id"])
    return {"mappings": mappings, "count": len(mappings), "message": "persisted import mappings"}


@router.get("/imports/batches")
def list_batches(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    with db.connect() as conn:
        batches = import_service.list_batches(conn, user["tenant_id"])
    return {"batches": batches, "count": len(batches), "message": "imported batches held for this customer"}


async def _read_import_request(request: Request) -> dict:
    data = await read_payload(request, file_fields=("file",))
    require_fields(data, ["file", "source", "idempotency_key"])
    # The plan requires every column field on the request; a saved mapping is used
    # as the fallback source for a column only when the field is still supplied.
    require_fields(data, _COST_COLUMNS)
    return data


@router.post("/imports/costs")
async def import_costs(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await _read_import_request(request)
    return import_service.import_costs(user, data)


@router.post("/imports/budgets")
async def import_budgets(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await _read_import_request(request)
    return import_service.import_budgets(user, data)


@router.post("/imports/corrections")
async def correct_import(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["batch_id", "row_number", "field_name", "new_value", "reason"])
    return import_service.correct_import(user, data)


@router.post("/budgets/{budget_id}/lock")
async def lock_budget(budget_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["note"])
    return budget_service.lock_budget(user, budget_id, data)


@router.post("/budgets/{budget_id}/new-version")
async def new_budget_version(budget_id: str, request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["note"])
    return budget_service.new_version(user, budget_id, data)


@router.post("/budgets/commitments")
async def record_commitment(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["building_id", "cost_code", "period", "amount", "currency", "commitment_ref", "idempotency_key"])
    return budget_service.record_commitment(user, data)


@router.get("/budgets/{budget_id}/position")
async def budget_position(budget_id: str, request: Request):
    user = current_user(request)
    if user.get("role") not in ("office_manager", "reporting_manager", "owner"):
        raise ApiError(403, "this view is available to managers and the owner")
    raw = request.query_params.get("period")
    if raw is None or str(raw).strip() == "":
        try:
            raw = (await read_payload(request)).get("period")
        except Exception:  # noqa: BLE001
            raw = None
    if raw is None or str(raw).strip() == "":
        raise ApiError(422, "period is required", field="period")
    with db.connect() as conn:
        return budget_service.position(conn, user, budget_id, str(raw).strip())
