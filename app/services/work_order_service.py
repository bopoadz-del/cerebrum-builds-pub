"""Work orders: creation, assignment, photos, completion, guarded transitions and silence exits."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app import config, schema
from app.errors import ApiError, as_date, require_file, text_value, validate_fixed
from app.money import business_today
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.adapters import file_storage_adapter as storage
from app.adapters import work_order_state_adapter as state
from app.services import alert_service, owner_scope, stock_service


def _history(conn, tenant_id: str, work_order_id: str, action: str, from_status: str | None, to_status: str | None, *, note: str | None = None, reason: str | None = None, actor_id: str | None = None) -> None:
    conn.execute(schema.work_order_history.insert().values(
        id=db.new_id("wohist"), tenant_id=tenant_id, work_order_id=work_order_id,
        action=action, from_status=from_status, to_status=to_status,
        note=note, reason=reason, actor_id=actor_id, created_at=db.now_iso(),
    ))


def _wo_get(conn, tenant_id: str, wo_id: str) -> dict[str, Any]:
    row = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant_id, schema.work_orders.c.id == wo_id)))
    if row is None:
        raise ApiError(404, "work order not found")
    return row


def _public(row: dict[str, Any], conn=None) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "building_id": row["building_id"],
        "owner_id": row["owner_id"],
        "work_order_no": row["work_order_no"],
        "title": row["title"],
        "description": row["description"],
        "priority": row["priority"],
        "status": row["status"],
        "reported_on": row["reported_on"],
        "assigned_user_id": row.get("assigned_user_id"),
        "assigned_contractor_id": row.get("assigned_contractor_id"),
        "completion_note": row.get("completion_note"),
    }
    return out


def create(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    required = ["building_id", "work_order_no", "title", "description", "priority", "reported_on", "idempotency_key"]
    for f in required:
        if f not in data or data.get(f) is None or (isinstance(data.get(f), str) and not str(data.get(f)).strip()):
            raise ApiError(422, f"{f} is required", field=f)
    validate_fixed(data, "priority", ["low", "medium", "high", "urgent"])
    priority = text_value(data, "priority")
    reported = as_date(data.get("reported_on"), "reported_on")
    today = business_today()
    if reported > today:
        raise ApiError(422, "reported_on cannot be in the future in the users' time zone", field="reported_on")
    building_id = text_value(data, "building_id")
    wo_no = text_value(data, "work_order_no")
    title = text_value(data, "title")
    description = text_value(data, "description")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        building = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.id == building_id)))
        if building is None:
            raise ApiError(404, "building not found")
        if not building.get("active"):
            raise ApiError(409, "this building is closed and takes no new work order")
        existing = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant, schema.work_orders.c.work_order_no == wo_no)))
        if existing:
            raise ApiError(422, "another work order of this customer already has this number", field="work_order_no")
        wo_id = db.new_id("wo")
        now = db.now_iso()
        conn.execute(schema.work_orders.insert().values(
            id=wo_id, tenant_id=tenant, building_id=building_id, owner_id=building["owner_id"],
            work_order_no=wo_no, title=title, description=description, priority=priority,
            status="open", reported_on=reported.isoformat(), assigned_user_id=None,
            assigned_contractor_id=None, assigned_at=None, completion_note=None,
            cancelled_reason=None, created_at=now, updated_at=now, created_by=user["id"], closed_at=None,
        ))
        _history(conn, tenant, wo_id, "created", None, "open", note=description, actor_id=user["id"])
        return {
            "id": wo_id, "building_id": building_id, "work_order_no": wo_no, "title": title,
            "description": description, "priority": priority, "status": "open",
            "reported_on": reported.isoformat(), "message": "work order opened",
        }

    resp, created = db.idempotent_tx(tenant, "POST /work-orders", key, fn)
    if created:
        log_event(tenant, user["id"], "work_order.create", "work_order", resp["id"], after=resp, category="create")
    return resp


def list_for_user(conn, user: dict[str, Any]) -> list[dict[str, Any]]:
    rows = owner_scope.visible_work_orders(conn, user["tenant_id"], user)
    return [_public(r, conn) for r in rows]


def read(conn, user: dict[str, Any], work_order_id: str) -> dict[str, Any]:
    tenant = user["tenant_id"]
    wo = owner_scope.require_work_order(conn, tenant, user, work_order_id)
    out = _public(wo, conn)
    files = []
    for f in storage.files_for_work_order(conn, tenant, work_order_id):
        public = storage.public_file(f, flags=f)
        uploader = None
        if f.get("uploaded_by"):
            u = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.id == f["uploaded_by"])))
            uploader = u["name"] if u else None
        public["uploaded_by"] = f.get("uploaded_by")
        public["uploaded_by_name"] = uploader
        files.append(public)
    history = db.rows(
        conn.execute(
            schema.work_order_history.select()
            .where(schema.work_order_history.c.tenant_id == tenant, schema.work_order_history.c.work_order_id == work_order_id)
            .order_by(schema.work_order_history.c.created_at)
        )
    )
    out["files"] = files
    out["history"] = history
    out["message"] = "work order"
    return out


def assign_technician(user: dict[str, Any], work_order_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    target_id = text_value(data, "user_id")
    if not target_id:
        raise ApiError(422, "user_id is required", field="user_id")
    note = text_value(data, "note")
    wo = None
    response = None
    with db.transaction() as conn:
        wo = _wo_get(conn, tenant, work_order_id)
        target = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.tenant_id == tenant, schema.user_profiles.c.id == target_id)))
        if target is None:
            raise ApiError(404, "technician not found")
        if target["role"] != "technician":
            raise ApiError(422, "user_id must name a technician", field="user_id")
        if target.get("blocked"):
            raise ApiError(409, "this technician's account is closed")
        if wo["status"] == "assigned" and wo.get("assigned_user_id") == target_id:
            response = {
                "work_order_id": work_order_id, "status": "assigned",
                "assigned_user_id": target_id,
                "message": "this work order is already assigned to this technician",
                "_unchanged": True,
            }
        else:
            if wo["status"] != "open":
                raise ApiError(409, f"only an open work order can be assigned; this one is {wo['status']}", extra={"work_order_id": work_order_id, "status": wo["status"]})
            now = db.now_iso()
            conn.execute(
                schema.work_orders.update().where(schema.work_orders.c.id == work_order_id).values(
                    status="assigned", assigned_user_id=target_id, assigned_contractor_id=None,
                    assigned_at=now, updated_at=now,
                )
            )
            _history(conn, tenant, work_order_id, "assigned_technician", wo["status"], "assigned", note=note, actor_id=user["id"])
            alert_service.queue_to_user(
                conn, tenant, target, kind="work_order_assigned",
                subject=f"Work order {wo['work_order_no']} assigned to you",
                body=f"You have been assigned work order {wo['work_order_no']} - {wo['title']} at {wo.get('building_id')}. {note or ''}".strip(),
            )
            alert_service.queue_to_owner(
                conn, tenant, wo["owner_id"], kind="work_order_assigned",
                subject=f"Work order {wo['work_order_no']} assigned",
                body=f"Work order {wo['work_order_no']} for your building was assigned to {target['name']}.",
            )
            response = {
                "work_order_id": work_order_id, "status": "assigned",
                "assigned_user_id": target_id, "message": "work order assigned to technician",
                "_before": wo, "_assigned_name": target["name"],
            }
    assert response is not None
    if not response.pop("_unchanged", False):
        before = response.pop("_before", None)
        assigned_name = response.pop("_assigned_name", "")
        log_event(
            tenant, user["id"], "work_order.assign_technician", "work_order", work_order_id,
            before={"status": before["status"], "assigned_user_id": before.get("assigned_user_id")},
            after={"status": "assigned", "assigned_user_id": target_id, "assigned_user_name": assigned_name},
            reason=note, category="change",
        )
    return response


def assign_contractor(user: dict[str, Any], work_order_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    contractor_id = text_value(data, "contractor_id")
    if not contractor_id:
        raise ApiError(422, "contractor_id is required", field="contractor_id")
    note = text_value(data, "note")
    response = None
    with db.transaction() as conn:
        wo = _wo_get(conn, tenant, work_order_id)
        contractor = db.first(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant, schema.contractors.c.id == contractor_id)))
        if contractor is None:
            raise ApiError(404, "contractor not found")
        if not contractor.get("active"):
            raise ApiError(409, "this contractor is closed and cannot be given new work")
        if wo["status"] == "assigned" and wo.get("assigned_contractor_id") == contractor_id:
            response = {
                "work_order_id": work_order_id, "status": "assigned",
                "assigned_contractor_id": contractor_id,
                "message": "this work order is already assigned to this contractor",
                "_unchanged": True,
            }
        else:
            if wo["status"] != "open":
                raise ApiError(409, f"only an open work order can be assigned; this one is {wo['status']}", extra={"work_order_id": work_order_id, "status": wo["status"]})
            eligible, failing = owner_scope_contractor_eligible(conn, tenant, contractor_id)
            if not eligible:
                names = "; ".join(f"{f['kind']}: {f['status']}" for f in failing)
                raise ApiError(409, f"this contractor cannot be assigned because required cover is not in force: {names}", field="contractor_id")
            now = db.now_iso()
            conn.execute(
                schema.work_orders.update().where(schema.work_orders.c.id == work_order_id).values(
                    status="assigned", assigned_contractor_id=contractor_id, assigned_user_id=None,
                    assigned_at=now, updated_at=now,
                )
            )
            _history(conn, tenant, work_order_id, "assigned_contractor", wo["status"], "assigned", note=note, actor_id=user["id"])
            alert_service.queue_to_contractor(
                conn, tenant, contractor_id, kind="work_order_assigned",
                subject=f"Work order {wo['work_order_no']} assigned to your company",
                body=f"Your company has been assigned work order {wo['work_order_no']} - {wo['title']}. {note or ''}".strip(),
            )
            alert_service.queue_to_owner(
                conn, tenant, wo["owner_id"], kind="work_order_assigned",
                subject=f"Work order {wo['work_order_no']} assigned",
                body=f"Work order {wo['work_order_no']} for your building was assigned to {contractor['name']}.",
            )
            response = {
                "work_order_id": work_order_id, "status": "assigned",
                "assigned_contractor_id": contractor_id, "message": "work order assigned to contractor",
                "_before": wo, "_assigned_name": contractor["name"],
            }
    assert response is not None
    if not response.pop("_unchanged", False):
        before = response.pop("_before", None)
        assigned_name = response.pop("_assigned_name", "")
        log_event(
            tenant, user["id"], "work_order.assign_contractor", "work_order", work_order_id,
            before={"status": before["status"], "assigned_contractor_id": before.get("assigned_contractor_id")},
            after={"status": "assigned", "assigned_contractor_id": contractor_id, "assigned_contractor_name": assigned_name},
            reason=note, category="change",
        )
    return response


def owner_scope_contractor_eligible(conn, tenant_id: str, contractor_id: str):
    from app.services import contractor_service
    return contractor_service.eligible_for_assignment(conn, tenant_id, contractor_id)


def _require_assignee_or_office(user: dict[str, Any], wo: dict[str, Any]) -> None:
    if user.get("role") == "office_manager":
        return
    if state.is_assignee(user, wo):
        return
    raise ApiError(403, "only the assignee or an office manager may add work to this order")


def upload_photo(user: dict[str, Any], work_order_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    validate_fixed(data, "kind", ["fault", "completion", "job_sheet", "other"])
    kind = text_value(data, "kind")
    if not kind:
        raise ApiError(422, "kind is required", field="kind")
    file_data = require_file(data, "file")
    note = text_value(data, "note")
    with db.transaction() as conn:
        wo = _wo_get(conn, tenant, work_order_id)
        _require_assignee_or_office(user, wo)
        if wo["status"] in ("closed", "cancelled"):
            raise ApiError(409, f"work order is {wo['status']} and takes no new work or files")
        frow = storage.store_file(
            conn, tenant, file_data["filename"], file_data["content"], file_data.get("content_type"),
            resource_type="work_order", resource_id=work_order_id, work_order_id=work_order_id,
            owner_id=wo["owner_id"], kind=kind, note=note, uploaded_by=user["id"],
            declared_size=file_data.get("declared_size"),
        )
        _history(conn, tenant, work_order_id, f"photo_{kind}", wo["status"], wo["status"], note=note, actor_id=user["id"])
        response = {
            "file_id": frow["id"], "work_order_id": work_order_id, "kind": kind,
            "filename": frow["filename"], "sha256": frow["sha256"], "size": frow["size"],
            "uploaded_at": frow["uploaded_at"],
            "duplicate_sha256": bool(frow["duplicate_sha256"]),
            "out_of_date": bool(frow["out_of_date"]),
            "message": "file stored as uploaded",
        }
        before = {"status": wo["status"]}
    log_event(
        tenant, user["id"], "work_order.photo", "work_order", work_order_id,
        before=before, after={"file_id": response["file_id"], "kind": kind, "sha256": response["sha256"], "size": response["size"]},
        category="change",
    )
    return response


def complete(user: dict[str, Any], work_order_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    completion_note = text_value(data, "completion_note")
    if not completion_note:
        raise ApiError(422, "completion_note is required", field="completion_note")
    file_data = require_file(data, "file")
    note = text_value(data, "note")
    with db.transaction() as conn:
        wo = _wo_get(conn, tenant, work_order_id)
        _require_assignee_or_office(user, wo)
        if wo["status"] in ("closed", "cancelled"):
            raise ApiError(409, f"work order is {wo['status']} and takes no new work", extra={"work_order_id": work_order_id, "status": wo["status"]})
        if wo["status"] not in ("open", "assigned", "in_progress", "on_hold"):
            raise ApiError(409, f"work order cannot be completed from status {wo['status']}", extra={"work_order_id": work_order_id, "status": wo["status"]})
        frow = storage.store_file(
            conn, tenant, file_data["filename"], file_data["content"], file_data.get("content_type"),
            resource_type="work_order", resource_id=work_order_id, work_order_id=work_order_id,
            owner_id=wo["owner_id"], kind="completion", note=note or "completion photo", uploaded_by=user["id"],
            declared_size=file_data.get("declared_size"),
        )
        now = db.now_iso()
        conn.execute(
            schema.work_orders.update().where(schema.work_orders.c.id == work_order_id).values(
                status="completed", completion_note=completion_note, updated_at=now,
            )
        )
        _history(conn, tenant, work_order_id, "completed", wo["status"], "completed", note=completion_note, actor_id=user["id"])
        alert_service.queue_to_owner(
            conn, tenant, wo["owner_id"], kind="work_order_completed",
            subject=f"Work order {wo['work_order_no']} completed",
            body=f"Work order {wo['work_order_no']} - {wo['title']} was marked completed: {completion_note}",
        )
        response = {"work_order_id": work_order_id, "status": "completed", "file_id": frow["id"], "message": "work order completed by assignee"}
        before = {"status": wo["status"]}
    log_event(tenant, user["id"], "work_order.complete", "work_order", work_order_id, before=before, after=response, category="change")
    return response


def _silence_days_waited(wo: dict[str, Any]) -> int:
    stamp = wo.get("assigned_at") or wo.get("created_at")
    try:
        day = datetime.fromisoformat(str(stamp)).date()
    except Exception:  # noqa: BLE001
        day = business_today()
    return (business_today() - day).days


def transition(user: dict[str, Any], work_order_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    event = text_value(data, "event")
    if not event:
        raise ApiError(422, "event is required", field="event")
    validate_fixed(data, "event", state.EVENTS)
    note = text_value(data, "note")
    reason = text_value(data, "reason")
    approval: dict[str, Any] = {"same_person": False}
    with db.transaction() as conn:
        wo = _wo_get(conn, tenant, work_order_id)
        state.require_actor(user, wo, event)
        current = wo["status"]
        try:
            target = state.next_status(current, event)
        except ApiError as exc:
            if exc.status_code == 409:
                raise ApiError(409, exc.message, extra={"work_order_id": work_order_id, "status": current}) from exc
            raise
        if event in ("cancel", "resolve_cancel") and not reason:
            raise ApiError(422, "reason is required for this transition", field="reason")
        if event in ("verify", "close", "resolve_done"):
            completed = db.first(
                conn.execute(
                    schema.work_order_history.select()
                    .where(
                        schema.work_order_history.c.tenant_id == tenant,
                        schema.work_order_history.c.work_order_id == work_order_id,
                        schema.work_order_history.c.action == "completed",
                    )
                    .order_by(schema.work_order_history.c.created_at.desc())
                )
            )
            producer = completed["actor_id"] if completed else wo.get("created_by")
            approval = owner_scope.guard_self_approval(
                conn, tenant, user, producer,
                "verify" if event == "verify" else "close",
            )
        if event == "no_answer":
            waited = _silence_days_waited(wo)
            allowed_days = config.work_order_silence_days()
            if waited < allowed_days:
                raise ApiError(409, f"no_answer needs {allowed_days} days without an answer; only {waited} day(s) have passed", extra={"work_order_id": work_order_id, "status": current})
            reason = reason or f"no answer after {waited} days"
        if event in ("close", "resolve_done"):
            if not (wo.get("completion_note") or "").strip():
                raise ApiError(422, "a work order cannot be closed without a completion note", field="completion_note")
            photos = db.rows(
                conn.execute(
                    schema.work_order_files.select().where(
                        schema.work_order_files.c.tenant_id == tenant,
                        schema.work_order_files.c.work_order_id == work_order_id,
                        schema.work_order_files.c.kind == "completion",
                    )
                )
            )
            if not photos:
                raise ApiError(422, "a work order cannot be closed without a completion photo", field="file")
        unwound: list[dict[str, Any]] = []
        if event in ("cancel", "resolve_cancel", "refuse", "no_answer"):
            unwound = stock_service.unwind_work_order_issues(conn, tenant, work_order_id, user["id"])
            if event == "refuse" and not reason:
                reason = "refused by assignee"
        now = db.now_iso()
        values: dict[str, Any] = {"status": target, "updated_at": now}
        if target == "cancelled":
            values["cancelled_reason"] = reason or note or event
        if target == "closed":
            values["closed_at"] = now
        conn.execute(schema.work_orders.update().where(schema.work_orders.c.id == work_order_id).values(**values))
        _history(conn, tenant, work_order_id, f"transition:{event}", current, target, note=note, reason=reason, actor_id=user["id"])
        if target in ("closed", "cancelled"):
            subject = f"Work order {wo['work_order_no']} " + ("closed" if target == "closed" else "cancelled")
            body = f"Work order {wo['work_order_no']} - {wo['title']} is now {target}."
            if reason:
                body += f" Reason: {reason}."
            alert_service.queue_to_owner(conn, tenant, wo["owner_id"], kind="work_order_closed", subject=subject, body=body)
        message = f"work order moved to {target}"
        if target in ("verified", "closed") and approval.get("same_person"):
            message += "; recorded as one and the same person: no other office_manager was available to verify or close it"
        response = {"work_order_id": work_order_id, "status": target, "message": message}
        before = {"status": current}
    log_event(
        tenant, user["id"], f"work_order.{event}", "work_order", work_order_id,
        before=before, after={"status": response["status"], "unwound_stock": unwound, "approval": approval},
        reason=reason, category="change",
    )
    return response
