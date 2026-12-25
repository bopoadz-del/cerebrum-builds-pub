from __future__ import annotations

from fastapi import APIRouter, Request

from app import schema
from app.errors import ApiError, read_payload, require_fields, text_value
from app.money import parse_period
from app.roles import require_role
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import budget_compare_adapter, database_adapter as db
from app.services import budget_service, owner_scope

router = APIRouter()


def _scope_codes(conn, user: dict, building_code: str | None) -> tuple[set[str] | None, str | None]:
    tenant = user["tenant_id"]
    if user.get("role") in ("office_manager", "reporting_manager"):
        return None, building_code
    if user.get("role") == "owner":
        codes = owner_scope.owner_codes(conn, tenant, user.get("owner_id"))
        if building_code and building_code not in codes:
            raise ApiError(404, "building not found")
        return codes, building_code
    if user.get("role") in ("contractor", "technician"):
        building_ids = owner_scope.building_ids_for_assignee(conn, tenant, user)
        codes = {b["code"] for b in db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant))) if b["id"] in building_ids}
        if building_code and building_code not in codes:
            raise ApiError(404, "building not found")
        return codes, building_code
    raise ApiError(403, "budget view is not available to this role")


@router.get("/budgets")
def list_budgets(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    with db.connect() as conn:
        budgets = budget_service.list_budgets(conn, user["tenant_id"])
    return {"budgets": budgets, "count": len(budgets), "message": "budget versions held for this customer"}


@router.get("/budget-vs-actual")
async def budget_vs_actual(request: Request):
    user = current_user(request)
    period = request.query_params.get("period")
    building_code = request.query_params.get("building_code")
    if period is None or not str(period).strip():
        try:
            body = await read_payload(request)
            period = body.get("period")
            if not building_code:
                building_code = body.get("building_code")
        except Exception:  # noqa: BLE001
            period = None
    if period is None or not str(period).strip():
        raise ApiError(422, "period is required", field="period")
    period = str(period).strip()
    parse_period(period)
    building_code = str(building_code).strip() if building_code else None
    tenant = user["tenant_id"]
    with db.connect() as conn:
        if building_code:
            building = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.code == building_code)))
            # Staff may compare a building code the register does not hold yet (an
            # empty comparison); a scoped caller naming a building outside their
            # scope is answered as if it did not exist.
            if building is None and user.get("role") not in ("office_manager", "reporting_manager"):
                raise ApiError(404, "building not found")
            if building is not None and user.get("role") == "owner" and building["owner_id"] != user.get("owner_id"):
                raise ApiError(404, "building not found")
        codes, target = _scope_codes(conn, user, building_code)
        result = budget_compare_adapter.compare(conn, tenant, period, building_code=target, owner_codes=codes if not target else None)
    result["message"] = "budget, committed and actual compared by building and cost code in exact decimals"
    return result


@router.post("/budget-alerts/check")
async def budget_alerts_check(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["period", "threshold_percent"])
    return budget_service.check_budget_alerts(user, data)
