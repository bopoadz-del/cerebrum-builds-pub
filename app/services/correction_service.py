"""Corrections at any stage, including locked records, keeping old versions and full history."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError, as_date, as_whole, text_value
from app.money import business_today
from app.audit_helpers import log_event
from app.adapters import database_adapter as db


def _corrected_value(data: dict[str, Any]) -> Any:
    if "new_value" not in data or data.get("new_value") is None:
        raise ApiError(422, "new_value is required", field="new_value")
    return data.get("new_value")


def _reason(data: dict[str, Any]) -> str:
    reason = text_value(data, "reason")
    if not reason:
        raise ApiError(422, "reason is required", field="reason")
    return reason


def correct_owner(user: dict[str, Any], owner_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    field = text_value(data, "field_name")
    allowed = ["name", "contact_email", "phone", "trn", "billing_address"]
    if field not in allowed:
        raise ApiError(422, f"field_name must be one of: {', '.join(allowed)}", field="field_name")
    reason = _reason(data)
    raw = _corrected_value(data)
    new_value = str(raw).strip()
    if field in ("name", "contact_email") and not new_value:
        raise ApiError(422, "new_value is required", field="new_value")
    if field == "contact_email" and ("@" not in new_value or new_value.startswith("@") or new_value.endswith("@")):
        raise ApiError(422, "new_value must be a valid e-mail address", field="new_value")
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant, schema.owners.c.id == owner_id)))
        if row is None:
            raise ApiError(404, "owner not found")
        old_value = str(row.get(field) if row.get(field) is not None else "")
        now = db.now_iso()
        conn.execute(schema.owners.update().where(schema.owners.c.id == owner_id).values(**{field: new_value, "updated_at": now}))
        correction_id = db.new_id("corr")
        conn.execute(schema.correction_versions.insert().values(
            id=correction_id, tenant_id=tenant, resource_type="owner", resource_id=owner_id,
            field_name=field, old_value=old_value, new_value=new_value, reason=reason,
            corrected_by=user["id"], corrected_at=now,
        ))
    log_event(tenant, user["id"], "owner.correction", "owner", owner_id,
              before={field: old_value}, after={field: new_value}, reason=reason, category="correction")
    return {
        "correction_id": correction_id, "owner_id": owner_id, "field_name": field,
        "old_value": old_value, "new_value": new_value, "message": "owner corrected; old version kept",
    }


def correct_building(user: dict[str, Any], building_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    field = text_value(data, "field_name")
    allowed = ["name", "code", "address", "units", "floors"]
    if field not in allowed:
        raise ApiError(422, f"field_name must be one of: {', '.join(allowed)}", field="field_name")
    reason = _reason(data)
    raw = _corrected_value(data)
    if field in ("units", "floors"):
        if raw in (None, ""):
            new_value = None
        else:
            new_value = as_whole(raw, "new_value", minimum=0)
    else:
        new_value = str(raw).strip()
        if not new_value:
            raise ApiError(422, "new_value is required", field="new_value")
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == building_id)))
        if row is None:
            raise ApiError(404, "building not found")
        old_value = row.get(field)
        if field == "code":
            other = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.code == new_value, schema.buildings.c.id != building_id)))
            if other:
                raise ApiError(422, "another building of this customer already has this code", field="code")
        now = db.now_iso()
        conn.execute(schema.buildings.update().where(schema.buildings.c.id == building_id).values(**{field: new_value, "updated_at": now}))
        if field == "code":
            # The corrected building code is carried into every budget, cost and
            # commitment total the building counted in (commitments join by id).
            conn.execute(
                schema.budget_lines.update()
                .where(
                    schema.budget_lines.c.tenant_id == tenant,
                    (schema.budget_lines.c.building_id == building_id) | (schema.budget_lines.c.building_code == str(old_value)),
                )
                .values(building_code=new_value, building_id=building_id, updated_at=now)
            )
            conn.execute(
                schema.cost_entries.update()
                .where(
                    schema.cost_entries.c.tenant_id == tenant,
                    (schema.cost_entries.c.building_id == building_id) | (schema.cost_entries.c.building_code == str(old_value)),
                )
                .values(building_code=new_value, building_id=building_id, updated_at=now)
            )
            affected_budgets = [r["budget_id"] for r in db.rows(conn.execute(schema.budget_lines.select().where(schema.budget_lines.c.tenant_id == tenant, schema.budget_lines.c.building_code == new_value)))]
            for bid in set(affected_budgets):
                budget_row = db.first(conn.execute(schema.budget_meta.select().where(schema.budget_meta.c.tenant_id == tenant, schema.budget_meta.c.id == bid)))
                if budget_row and budget_row.get("status") == "locked":
                    conn.execute(
                        schema.budget_meta.update().where(schema.budget_meta.c.id == bid)
                        .values(status="draft", approver_id=None, approval_note="approval no longer holds after building correction; lock again", locked_at=None)
                    )
        correction_id = db.new_id("corr")
        conn.execute(schema.correction_versions.insert().values(
            id=correction_id, tenant_id=tenant, resource_type="building", resource_id=building_id,
            field_name=field, old_value=str(old_value if old_value is not None else ""),
            new_value=str(new_value if new_value is not None else ""), reason=reason,
            corrected_by=user["id"], corrected_at=now,
        ))
    log_event(tenant, user["id"], "building.correction", "building", building_id,
              before={field: old_value}, after={field: new_value}, reason=reason, category="correction")
    return {
        "correction_id": correction_id, "building_id": building_id, "field_name": field,
        "old_value": str(old_value if old_value is not None else ""),
        "new_value": str(new_value if new_value is not None else ""),
        "message": "building corrected; old version kept",
    }


def correct_work_order(user: dict[str, Any], work_order_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    field = text_value(data, "field_name")
    allowed = ["title", "description", "priority", "reported_on", "work_order_no", "completion_note", "assigned_user_id", "assigned_contractor_id", "building_id"]
    if field not in allowed:
        raise ApiError(422, f"field_name must be one of: {', '.join(allowed)}", field="field_name")
    reason = _reason(data)
    raw = _corrected_value(data)
    new_value: Any
    if field == "priority":
        new_value = str(raw).strip()
        if new_value not in ("low", "medium", "high", "urgent"):
            raise ApiError(422, "new_value must be one of: low, medium, high, urgent", field="new_value")
    elif field == "reported_on":
        day = as_date(raw, "new_value")
        if day > business_today():
            raise ApiError(422, "new_value cannot be in the future in the users' time zone", field="new_value")
        new_value = day.isoformat()
    elif field in ("assigned_user_id", "assigned_contractor_id", "building_id"):
        new_value = None if raw in (None, "", "null") else str(raw).strip()
        if field == "building_id" and new_value is None:
            raise ApiError(422, "new_value is required", field="new_value")
    else:
        new_value = str(raw).strip()
        if not new_value and field != "completion_note":
            raise ApiError(422, "new_value is required", field="new_value")
    with db.transaction() as conn:
        row = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant, schema.work_orders.c.id == work_order_id)))
        if row is None:
            raise ApiError(404, "work order not found")
        old_value = row.get(field)
        update_values: dict[str, Any] = {field: new_value}
        if field == "work_order_no":
            other = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant, schema.work_orders.c.work_order_no == new_value, schema.work_orders.c.id != work_order_id)))
            if other:
                raise ApiError(422, "another work order of this customer already has this number", field="work_order_no")
        elif field == "assigned_user_id":
            if new_value is not None:
                target = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.tenant_id == tenant, schema.user_profiles.c.id == new_value)))
                if target is None:
                    raise ApiError(404, "technician not found")
                if target["role"] != "technician":
                    raise ApiError(422, "new_value must name a technician", field="new_value")
                update_values["assigned_contractor_id"] = None
        elif field == "assigned_contractor_id":
            if new_value is not None:
                contractor = db.first(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant, schema.contractors.c.id == new_value)))
                if contractor is None:
                    raise ApiError(404, "contractor not found")
                if not contractor.get("active"):
                    raise ApiError(409, "this contractor is closed")
                from app.services import contractor_service
                eligible, failing = contractor_service.eligible_for_assignment(conn, tenant, new_value)
                if not eligible:
                    names = "; ".join(f"{f['kind']}: {f['status']}" for f in failing)
                    raise ApiError(409, f"this contractor cannot hold this order because required cover is not in force: {names}", field="new_value")
                update_values["assigned_user_id"] = None
        elif field == "building_id":
            building = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == new_value)))
            if building is None:
                raise ApiError(404, "building not found")
            update_values["building_id"] = new_value
            # The corrected building carries its owner into every total, report and scope the order counts in.
            update_values["owner_id"] = building["owner_id"]
        now = db.now_iso()
        update_values["updated_at"] = now
        conn.execute(schema.work_orders.update().where(schema.work_orders.c.id == work_order_id).values(**update_values))
        conn.execute(schema.work_order_history.insert().values(
            id=db.new_id("wohist"), tenant_id=tenant, work_order_id=work_order_id,
            action="correction", from_status=row["status"], to_status=row["status"],
            note=f"corrected {field}: {old_value!r} -> {new_value!r}", reason=reason, actor_id=user["id"], created_at=now,
        ))
        correction_id = db.new_id("corr")
        conn.execute(schema.correction_versions.insert().values(
            id=correction_id, tenant_id=tenant, resource_type="work_order", resource_id=work_order_id,
            field_name=field, old_value=str(old_value if old_value is not None else ""),
            new_value=str(new_value if new_value is not None else ""), reason=reason,
            corrected_by=user["id"], corrected_at=now,
        ))
        fresh = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.id == work_order_id)))
        status = fresh["status"]
        from app.services import alert_service
        alert_service.queue_to_owner(
            conn, tenant, fresh["owner_id"], kind="correction_recorded",
            subject=f"Work order {fresh['work_order_no']} corrected",
            body=f"Work order {fresh['work_order_no']} field {field} was corrected from {old_value!r} to {new_value!r}: {reason}.",
        )
        if field == "assigned_user_id" and new_value:
            target = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.tenant_id == tenant, schema.user_profiles.c.id == new_value)))
            if target:
                alert_service.queue_to_user(
                    conn, tenant, target, kind="correction_recorded",
                    subject=f"Work order {fresh['work_order_no']} assigned to you after correction",
                    body=f"You are now the assignee of work order {fresh['work_order_no']} ({fresh['title']}): {reason}.",
                )
        if field == "assigned_contractor_id" and new_value:
            alert_service.queue_to_contractor(
                conn, tenant, new_value, kind="correction_recorded",
                subject=f"Work order {fresh['work_order_no']} assigned to your company after correction",
                body=f"Your company is now assigned work order {fresh['work_order_no']} ({fresh['title']}): {reason}.",
            )
    locked = row["status"] == "closed"
    log_event(tenant, user["id"], "work_order.correction", "work_order", work_order_id,
              before={field: old_value}, after={field: new_value, "status": status}, reason=reason, category="correction")
    return {
        "correction_id": correction_id, "work_order_id": work_order_id, "field_name": field,
        "old_value": str(old_value if old_value is not None else ""),
        "new_value": str(new_value if new_value is not None else ""),
        "status": status,
        "message": ("closed work order corrected by office_manager or reporting_manager; old version and history kept"
                    if locked else "work order corrected; old version kept"),
    }


def correct_cover(conn, user: dict[str, Any], contractor_id: str, cover_id: str, data: dict[str, Any]) -> dict[str, Any]:
    from app.services import contractor_service
    result = contractor_service.correct_cover(conn, user, contractor_id, cover_id, data)
    before = result.pop("_before", None)
    log_event(user["tenant_id"], user["id"], "contractor_cover.correction", "contractor_cover", cover_id,
              before={"field": result["field_name"], "old_value": result["old_value"]},
              after={"field": result["field_name"], "new_value": result["new_value"]},
              reason=text_value(data, "reason"), category="correction")
    return result


def correct_invoice(user: dict[str, Any], invoice_id: str, data: dict[str, Any]) -> dict[str, Any]:
    from app.services import invoice_service
    return invoice_service.correct(user, invoice_id, data)


def correct_import(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    from app.services import import_service
    return import_service.correct_import(user, data)
