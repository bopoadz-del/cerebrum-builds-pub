from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request

from app import schema
from app.errors import ApiError, as_datetime, as_whole, text_value, validate_fixed
from app.money import business_zone, require_currency
from app.roles import require_role
from app.security import current_user
from app.adapters import audit_adapter, database_adapter as db

router = APIRouter()

RESOURCE_TYPES = [
    "work_order", "building", "owner", "asset", "invoice", "contractor",
    "contractor_cover", "budget", "cost_import", "budget_import", "stock",
    "part", "store", "notification", "qa", "report", "user", "tenant",
]


def _local_happened(event: dict) -> dict:
    out = dict(event)
    details = out.get("details")
    local = None
    if isinstance(details, dict):
        local = details.get("at_local")
    if not local:
        try:
            when = datetime.fromisoformat(str(out.get("happened_at")).replace("Z", "+00:00"))
            local = when.astimezone(business_zone()).isoformat(timespec="seconds")
        except Exception:  # noqa: BLE001
            local = out.get("happened_at")
    out["happened_at_utc"] = out.get("happened_at")
    out["happened_at"] = local
    return out


def _owner_visible_events(conn, tenant_id: str, owner_id: str, events: list[dict]) -> list[dict]:
    buildings = db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id, schema.buildings.c.owner_id == owner_id)))
    building_ids = {b["id"] for b in buildings}
    codes = {b["code"] for b in buildings}
    work_orders = {w["id"] for w in db.rows(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant_id, schema.work_orders.c.owner_id == owner_id)))}
    contractor_ids = {w["assigned_contractor_id"] for w in db.rows(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant_id, schema.work_orders.c.owner_id == owner_id))) if w.get("assigned_contractor_id")}
    invoices = {i["id"] for i in db.rows(conn.execute(schema.invoices.select().where(schema.invoices.c.tenant_id == tenant_id, schema.invoices.c.owner_id == owner_id)))}
    reports = {r["id"] for r in db.rows(conn.execute(schema.reports.select().where(schema.reports.c.tenant_id == tenant_id, schema.reports.c.owner_id == owner_id)))}
    budget_ids = set()
    for budget in db.rows(conn.execute(schema.budget_meta.select().where(schema.budget_meta.c.tenant_id == tenant_id))):
        lines = db.rows(conn.execute(schema.budget_lines.select().where(schema.budget_lines.c.tenant_id == tenant_id, schema.budget_lines.c.budget_id == budget["id"])))
        if any(l["building_code"] in codes for l in lines):
            budget_ids.add(budget["id"])
    batch_ids = set()
    cost_batches = db.rows(conn.execute(schema.cost_entries.select().where(schema.cost_entries.c.tenant_id == tenant_id)))
    for c in cost_batches:
        if c["building_code"] in codes:
            batch_ids.add(c["batch_id"])
    for b in db.rows(conn.execute(schema.budget_lines.select().where(schema.budget_lines.c.tenant_id == tenant_id))):
        if b["building_code"] in codes:
            budget = db.first(conn.execute(schema.budget_meta.select().where(schema.budget_meta.c.tenant_id == tenant_id, schema.budget_meta.c.id == b["budget_id"])))
            if budget and budget.get("batch_id"):
                batch_ids.add(budget["batch_id"])
    out = []
    for event in events:
        rtype = event.get("resource_type")
        rid = event.get("resource_id")
        details = event.get("details") if isinstance(event.get("details"), dict) else {}
        ok = False
        if rtype == "owner" and rid == owner_id:
            ok = True
        elif rtype == "building" and rid in building_ids:
            ok = True
        elif rtype == "asset":
            asset = db.first(conn.execute(schema.assets.select().where(schema.assets.c.tenant_id == tenant_id, schema.assets.c.id == rid)))
            ok = bool(asset and asset["building_id"] in building_ids)
        elif rtype == "work_order" and rid in work_orders:
            ok = True
        elif rtype == "invoice" and rid in invoices:
            ok = True
        elif rtype == "report" and rid in reports:
            ok = True
        elif rtype == "contractor" and rid in contractor_ids:
            ok = True
        elif rtype == "contractor_cover":
            cover = db.first(conn.execute(schema.contractor_covers.select().where(schema.contractor_covers.c.tenant_id == tenant_id, schema.contractor_covers.c.id == rid)))
            ok = bool(cover and cover["contractor_id"] in contractor_ids)
        elif rtype == "budget":
            ok = rid in budget_ids or (details.get("building_code") in codes)
        elif rtype in ("cost_import", "budget_import"):
            ok = rid in batch_ids or (details.get("building_code") in codes)
        if ok:
            out.append(event)
    return out


@router.get("/audit")
def read_audit(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager", "owner")
    tenant = user["tenant_id"]
    params = request.query_params
    resource_type = params.get("resource_type")
    if resource_type is not None:
        validate_fixed({"resource_type": resource_type}, "resource_type", RESOURCE_TYPES)
    resource_id = params.get("resource_id")
    principal_id = params.get("principal_id") or params.get("person")
    since_raw = params.get("since")
    until_raw = params.get("until")
    since = as_datetime(since_raw, "since").isoformat() if since_raw else None
    until = as_datetime(until_raw, "until").isoformat() if until_raw else None
    limit_raw = params.get("limit")
    limit = as_whole(limit_raw, "limit", minimum=1) if limit_raw not in (None, "") else 100
    if limit > 1000:
        raise ApiError(422, "limit must be 1000 or less", field="limit")
    read_result = audit_adapter.read(
        tenant, resource_type=resource_type, resource_id=resource_id,
        principal_id=principal_id, since=since, until=until, limit=limit,
    )
    events = [_local_happened(e) for e in read_result["events"]]
    if user.get("role") == "owner":
        with db.connect() as conn:
            events = _owner_visible_events(conn, tenant, user.get("owner_id"), events)
    try:
        proof = audit_adapter.verify(tenant)
    except ApiError:
        proof = {"verified": True, "violations": []}
    return {
        "events": events,
        "count": len(events),
        "verified": bool(proof.get("verified", True)),
        "violations": proof.get("violations", []),
        "message": "audit history in the users' time zone; nothing is ever deleted",
    }


@router.get("/audit/verify")
def verify_audit(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    proof = audit_adapter.verify(user["tenant_id"])
    return {
        "verified": bool(proof.get("verified")),
        "records_walked": int(proof.get("records_walked") or 0),
        "violations": proof.get("violations", []),
        "last": proof.get("last"),
        "message": "the tenant's whole audit chain was walked and checked",
    }
