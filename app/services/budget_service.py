"""Budget locking, new versions, commitments, position view and overrun alerts."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError, as_decimal, as_whole, decimal_text, text_value
from app.money import parse_period, require_currency
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.adapters import budget_adapter, budget_compare_adapter
from app.services import alert_service


def list_budgets(conn, tenant_id: str) -> list[dict[str, Any]]:
    rows = db.rows(
        conn.execute(
            schema.budget_meta.select()
            .where(schema.budget_meta.c.tenant_id == tenant_id)
            .order_by(schema.budget_meta.c.created_at.desc())
        )
    )
    return [
        {
            "id": r["id"], "budget_id": r["id"], "version": int(r["version"]),
            "status": r["status"], "source": r.get("source"), "filename": r.get("filename"),
            "replaces_version": r.get("replaces_version"),
            "replaces_budget_id": r.get("replaces_budget_id"),
            "drafter_id": r.get("drafter_id"), "approver_id": r.get("approver_id"),
            "created_at": r.get("created_at"), "locked_at": r.get("locked_at"),
        }
        for r in rows
    ]


def _budget(conn, tenant_id: str, budget_id: str) -> dict[str, Any]:
    row = budget_adapter.get_budget(conn, tenant_id, budget_id)
    if row is None:
        raise ApiError(404, "budget not found")
    return row


def lock_budget(user: dict[str, Any], budget_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    note = text_value(data, "note")
    if not note:
        raise ApiError(422, "note is required", field="note")
    with db.transaction() as conn:
        budget = _budget(conn, tenant, budget_id)
        if budget["status"] != "draft":
            raise ApiError(409, f"budget version {budget['version']} is already {budget['status']}")
        if user.get("role") not in ("office_manager", "reporting_manager"):
            raise ApiError(403, "only a manager may lock a budget")
        if budget["drafter_id"] == user["id"]:
            raise ApiError(409, "a budget must be locked by somebody other than the person who drafted it", field="approved_by")
        locked = budget_adapter.lock_budget(conn, budget, user["id"], note)
        alert_service.queue_to_office(
            conn, tenant, kind="budget_version_locked",
            subject=f"Budget version {locked['version']} locked",
            body=f"Budget version {locked['version']} was locked by {user['name']} ({user['id']}). Note: {note}",
        )
        response = {
            "budget_id": budget_id, "version": int(locked["version"]), "status": "locked",
            "approved_by": user["id"],
            "message": "budget locked by a second person; the old state is kept in the audit history",
        }
        before = {"status": budget["status"]}
    log_event(tenant, user["id"], "budget.lock", "budget", budget_id, before=before, after=response, reason=note, category="approval")
    return response


def new_version(user: dict[str, Any], budget_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    note = text_value(data, "note")
    if not note:
        raise ApiError(422, "note is required", field="note")
    unchanged = False
    with db.transaction() as conn:
        old = _budget(conn, tenant, budget_id)
        existing = db.first(
            conn.execute(
                schema.budget_meta.select().where(
                    schema.budget_meta.c.tenant_id == tenant,
                    schema.budget_meta.c.replaces_budget_id == budget_id,
                    schema.budget_meta.c.status == "draft",
                )
            )
        )
        if existing is not None:
            response = {
                "budget_id": existing["id"], "version": int(existing["version"]),
                "replaces_version": int(existing["replaces_version"] or old["version"]),
                "status": existing["status"],
                "message": "a draft version created from this budget version already stands; the old version stays immutable",
            }
            unchanged = True
            old_snapshot = None
        else:
            new = budget_adapter.create_new_version(conn, tenant, old, user["id"], note)
            response = {
                "budget_id": new["id"], "version": int(new["version"]),
                "replaces_version": int(new["replaces_version"]), "status": "draft",
                "message": f"new budget version created from version {int(old['version'])}, naming the version it replaces; the old version stays immutable",
            }
            old_snapshot = {"budget_id": old["id"], "version": old["version"], "status": old["status"]}
    if not unchanged:
        log_event(tenant, user["id"], "budget.new_version", "budget", response["budget_id"],
                  before=old_snapshot, after=response, reason=note, category="create")
    return response


def record_commitment(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    required = ["building_id", "cost_code", "period", "amount", "currency", "commitment_ref", "idempotency_key"]
    for f in required:
        if f not in data or data.get(f) is None or (isinstance(data.get(f), str) and not str(data.get(f)).strip()):
            raise ApiError(422, f"{f} is required", field=f)
    building_id = text_value(data, "building_id")
    cost_code = text_value(data, "cost_code")
    period = text_value(data, "period")
    parse_period(period)
    amount = as_decimal(data.get("amount"), "amount", places=2, minimum=Decimal("0"))
    currency = (text_value(data, "currency") or "").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ApiError(422, "currency must be a three-letter code", field="currency")
    ref = text_value(data, "commitment_ref")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        building = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == building_id)))
        if building is None:
            raise ApiError(404, "building not found")
        existing = db.first(conn.execute(schema.budget_commitments.select().where(schema.budget_commitments.c.tenant_id == tenant, schema.budget_commitments.c.commitment_ref == ref)))
        if existing:
            raise ApiError(422, "another commitment of this customer already has this reference", field="commitment_ref")
        cid = db.new_id("commit")
        conn.execute(schema.budget_commitments.insert().values(
            id=cid, tenant_id=tenant, building_id=building_id, cost_code=cost_code,
            period=period, amount=decimal_text(amount), currency=currency,
            commitment_ref=ref, idempotency_key=key, created_at=db.now_iso(), created_by=user["id"],
        ))
        return {
            "commitment_id": cid, "building_id": building_id, "cost_code": cost_code,
            "period": period, "amount": float(amount), "currency": currency,
            "message": "committed spend recorded",
        }

    resp, created = db.idempotent_tx(tenant, "POST /budgets/commitments", key, fn)
    if created:
        log_event(tenant, user["id"], "budget.commitment", "budget", resp["commitment_id"], after=resp, category="create")
    return resp


def position(conn, user: dict[str, Any], budget_id: str, period: str) -> dict[str, Any]:
    tenant = user["tenant_id"]
    parse_period(period)
    budget = _budget(conn, tenant, budget_id)
    owner_codes = None
    if user.get("role") == "owner":
        from app.services import owner_scope
        owner_codes = owner_scope.owner_codes(conn, tenant, user.get("owner_id"))
        lines = db.rows(conn.execute(schema.budget_lines.select().where(schema.budget_lines.c.tenant_id == tenant, schema.budget_lines.c.budget_id == budget_id)))
        if not any(l["building_code"] in owner_codes for l in lines):
            raise ApiError(404, "budget not found")
    result = budget_adapter.position(conn, tenant, budget_id, period, owner_codes=owner_codes)
    result["message"] = "budget position for " + period
    return result


def _notification_keys(conn, tenant_id: str) -> set[str]:
    rows = db.rows(conn.execute(schema.notifications.select().where(schema.notifications.c.tenant_id == tenant_id)))
    return {r["dedupe_key"] for r in rows if r.get("dedupe_key")}


def raise_overrun_alerts(conn, tenant_id: str, period: str, threshold_percent: float, *, actor_id: str | None = None) -> tuple[list[dict[str, Any]], int]:
    over = budget_compare_adapter.over_budget_buildings(conn, tenant_id, period, threshold_percent=threshold_percent)
    existing = _notification_keys(conn, tenant_id)
    raised = 0
    for item in over:
        base = f"budget_overrun:{period}:{item['building_code']}:{item['actual_total']}:{item['budget_total']}:{threshold_percent}"
        recipients = alert_service.office_recipients(conn, tenant_id)
        for idx, recipient in enumerate(recipients):
            key = f"{base}:{idx}"
            if key in existing:
                continue
            alert_service.queue_to_office(
                conn, tenant_id, kind="budget_overrun",
                subject=f"Budget overrun at building {item['building_code']} for {period}",
                body=(
                    f"Building {item['building_code']} is over budget for {period}: budget {item['budget_total']}, "
                    f"actual {item['actual_total']} ({item['over_percent']}% over)."
                ),
                dedupe_key=base,
            )
            existing.add(key)
            raised += 1
    return over, raised


def check_budget_alerts(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    period = text_value(data, "period")
    if not period:
        raise ApiError(422, "period is required", field="period")
    parse_period(period)
    if "threshold_percent" not in data or data.get("threshold_percent") is None:
        raise ApiError(422, "threshold_percent is required", field="threshold_percent")
    threshold = as_decimal(data.get("threshold_percent"), "threshold_percent", places=2, minimum=Decimal("0"))
    with db.transaction() as conn:
        over, raised = raise_overrun_alerts(conn, tenant, period, float(threshold))
    log_event(tenant, user["id"], "budget.overrun_check", "budget", None,
              after={"period": period, "threshold_percent": float(threshold), "over_budget": over, "alerts_raised": raised},
              category="change")
    return {
        "over_budget": over, "alerts_raised": raised,
        "message": f"{raised} budget-overrun notice(s) stored; held recipients are told and the worker delivers",
    }
