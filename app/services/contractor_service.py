"""Contractors, their covers, required-cover rules and expiry evaluation."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError, as_date, as_decimal, as_whole, decimal_text, require_file, text_value
from app.money import business_today
from app.audit_helpers import log_event
from app.adapters import database_adapter as db, cover_adapter, file_storage_adapter as storage
from app.services import alert_service, owner_scope


def _email(value: str, field: str = "contact_email") -> str:
    email = value.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise ApiError(422, f"{field} must be a valid e-mail address", field=field)
    return email


def get_contractor(conn, tenant_id: str, contractor_id: str) -> dict[str, Any]:
    row = db.first(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant_id, schema.contractors.c.id == contractor_id)))
    if row is None:
        raise ApiError(404, "contractor not found")
    return row


def create_contractor(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    name = (text_value(data, "name") or "").strip()
    email_raw = (text_value(data, "contact_email") or "").strip()
    licence = (text_value(data, "trade_licence_no") or "").strip()
    if not name:
        raise ApiError(422, "name is required", field="name")
    if not email_raw:
        raise ApiError(422, "contact_email is required", field="contact_email")
    email = _email(email_raw)
    if not licence:
        raise ApiError(422, "trade_licence_no is required", field="trade_licence_no")
    phone = text_value(data, "phone")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        cid = db.new_id("contractor")
        now = db.now_iso()
        conn.execute(schema.contractors.insert().values(
            id=cid, tenant_id=tenant, name=name, contact_email=email, phone=phone,
            trade_licence_no=licence, active=True, created_at=now, updated_at=now, created_by=user["id"],
        ))
        return {"id": cid, "name": name, "contact_email": email, "phone": phone, "trade_licence_no": licence, "message": "contractor created"}

    resp, created = db.idempotent_tx(tenant, "POST /contractors", key, fn)
    if created:
        log_event(tenant, user["id"], "contractor.create", "contractor", resp["id"], after=resp, category="create")
    return resp


def update_contractor(conn, user: dict[str, Any], contractor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    row = get_contractor(conn, tenant, contractor_id)
    name = (text_value(data, "name") or "").strip()
    email_raw = (text_value(data, "contact_email") or "").strip()
    licence = (text_value(data, "trade_licence_no") or "").strip()
    if not name:
        raise ApiError(422, "name is required", field="name")
    if not email_raw:
        raise ApiError(422, "contact_email is required", field="contact_email")
    email = _email(email_raw)
    if not licence:
        raise ApiError(422, "trade_licence_no is required", field="trade_licence_no")
    phone = data.get("phone") if "phone" in data else row.get("phone")
    now = db.now_iso()
    conn.execute(schema.contractors.update().where(schema.contractors.c.id == contractor_id).values(
        name=name, contact_email=email, phone=phone, trade_licence_no=licence, updated_at=now,
    ))
    return {"id": contractor_id, "name": name, "contact_email": email, "phone": phone, "trade_licence_no": licence, "message": "contractor updated", "_before": row}


def delete_contractor(conn, user: dict[str, Any], contractor_id: str) -> dict[str, Any]:
    tenant = user["tenant_id"]
    row = get_contractor(conn, tenant, contractor_id)
    conn.execute(schema.contractors.update().where(schema.contractors.c.id == contractor_id).values(active=False, updated_at=db.now_iso()))
    return {"deleted": True, "contractor_id": contractor_id, "message": "contractor soft-closed", "_before": row}


def _validate_dates(valid_from: Any, valid_to: Any, *, from_field: str = "valid_from", to_field: str = "valid_to") -> tuple[str, str]:
    start = as_date(valid_from, from_field)
    end = as_date(valid_to, to_field)
    if end < start:
        raise ApiError(422, f"{to_field} must not be before {from_field}", field=to_field)
    return start.isoformat(), end.isoformat()


def _cover_file_flags(conn, file_id: str | None) -> dict[str, bool]:
    if not file_id:
        return {"duplicate_sha256": False, "out_of_date": False, "used_before": False}
    row = storage.get_file(conn, "", file_id) if False else None
    return {"duplicate_sha256": False, "out_of_date": False, "used_before": False}


def cover_public(conn, cover: dict[str, Any], day: date | None = None) -> dict[str, Any]:
    day = day or business_today()
    status = cover_adapter.cover_status(cover, day)
    flags = {"duplicate_sha256": False, "out_of_date": False, "used_before": False}
    uploaded_at = None
    uploaded_by = None
    uploaded_by_name = None
    if cover.get("file_id"):
        frow = db.first(conn.execute(schema.work_order_files.select().where(schema.work_order_files.c.id == cover["file_id"])))
        if frow:
            frow = storage.dynamic_flags(conn, frow)
            flags = {
                "duplicate_sha256": bool(frow.get("duplicate_sha256")),
                "out_of_date": bool(frow.get("out_of_date")),
                "used_before": bool(frow.get("used_before")),
            }
            uploaded_at = frow.get("uploaded_at")
            uploaded_by = frow.get("uploaded_by")
            if uploaded_by:
                u = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.id == uploaded_by)))
                uploaded_by_name = u["name"] if u else None
    return {
        "id": cover["id"],
        "cover_id": cover["id"],
        "contractor_id": cover["contractor_id"],
        "kind": cover["kind"],
        "issuer": cover["issuer"],
        "number": cover["number"],
        "insured": cover["insured"],
        "sum": float(Decimal(cover["sum"])) if cover.get("sum") is not None else None,
        "currency": cover.get("currency"),
        "valid_from": cover["valid_from"],
        "valid_to": cover["valid_to"],
        "status": status,
        "file_id": cover.get("file_id"),
        "uploaded_at": uploaded_at,
        "uploaded_by": uploaded_by,
        "uploaded_by_name": uploaded_by_name,
        "duplicate_sha256": flags["duplicate_sha256"],
        "out_of_date": flags["out_of_date"],
        "used_before": flags["used_before"],
        "withdrawn_from": cover.get("withdrawn_from"),
        "withdrawn_reason": cover.get("withdrawn_reason"),
        "active": bool(cover.get("active")),
    }


def register_cover(user: dict[str, Any], contractor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    required = ["kind", "issuer", "number", "insured", "sum", "currency", "valid_from", "valid_to", "file", "idempotency_key"]
    for f in required:
        if f not in data or data[f] is None or (isinstance(data[f], str) and not data[f].strip()):
            raise ApiError(422, f"{f} is required", field=f)
    kind = text_value(data, "kind") or ""
    issuer = text_value(data, "issuer") or ""
    number = text_value(data, "number") or ""
    insured = text_value(data, "insured") or ""
    total = as_decimal(data.get("sum"), "sum", places=2, minimum=Decimal("0"))
    currency = (text_value(data, "currency") or "").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ApiError(422, "currency must be a three-letter code", field="currency")
    valid_from, valid_to = _validate_dates(data.get("valid_from"), data.get("valid_to"))
    file_data = require_file(data, "file")
    key = text_value(data, "idempotency_key")
    today = business_today()

    def fn(conn):
        get_contractor(conn, tenant, contractor_id)
        # Cover approval: only an office_manager may approve a cover, and the audit
        # payload records whether one and the same person approved it (no other
        # office_manager available) or a second manager also exists.
        same_person = not owner_scope.other_office_manager_exists(conn, tenant, user["id"])
        approval = {
            "producer_id": user["id"], "same_person": same_person,
            "note": "one and the same person: no other office_manager is available to approve it"
            if same_person else "another office_manager is available to approve covers",
        }
        cover_id = db.new_id("cover")
        out_of_date = date.fromisoformat(valid_to) < today
        frow = storage.store_file(
            conn, tenant, file_data["filename"], file_data["content"], file_data.get("content_type"),
            resource_type="contractor_cover", resource_id=cover_id, owner_id=None,
            kind="cover_scan", uploaded_by=user["id"], out_of_date=out_of_date,
            declared_size=file_data.get("declared_size"),
        )
        now = db.now_iso()
        cover = {
            "id": cover_id, "tenant_id": tenant, "contractor_id": contractor_id,
            "kind": kind, "issuer": issuer, "number": number, "insured": insured,
            "sum": decimal_text(total), "currency": currency,
            "valid_from": valid_from, "valid_to": valid_to, "file_id": frow["id"],
            "active": True, "withdrawn_from": None, "withdrawn_reason": None,
            "created_at": now, "updated_at": now, "created_by": user["id"],
        }
        conn.execute(schema.contractor_covers.insert().values(**cover))
        status = cover_adapter.cover_status(cover, today)
        return {
            "cover_id": cover_id, "contractor_id": contractor_id, "kind": kind, "issuer": issuer,
            "number": number, "insured": insured, "sum": float(total), "currency": currency,
            "valid_from": valid_from, "valid_to": valid_to, "status": status,
            "file_id": frow["id"],
            "message": "cover registered"
            + ("; recorded as one and the same person: no other office_manager was available to approve it" if approval.get("same_person") else ""),
            "_approval": approval,
        }

    resp, created = db.idempotent_tx(tenant, "POST /contractors/covers", key, fn)
    approval_payload = resp.pop("_approval", {"same_person": False})
    if created:
        log_event(tenant, user["id"], "contractor_cover.register", "contractor_cover", resp["cover_id"],
                  after={**resp, "approval": approval_payload}, category="create")
    return resp


def covers_for_contractor(conn, user: dict[str, Any], contractor_id: str) -> dict[str, Any]:
    tenant = user["tenant_id"]
    owner_scope.require_contractor(conn, tenant, user, contractor_id)
    day = business_today()
    covers = [cover_public(conn, c, day) for c in cover_adapter.list_covers(conn, tenant, contractor_id)]
    required = cover_adapter.evaluate_required(conn, tenant, contractor_id, day)
    failing = [e for e in required if e["status"] != "in_force"]
    return {
        "contractor_id": contractor_id,
        "covers": covers,
        "required_covers": required,
        "status": "in_force" if not failing else "not_eligible",
        "message": "covers evaluated on " + day.isoformat(),
    }


def _cover(conn, tenant_id: str, contractor_id: str, cover_id: str) -> dict[str, Any]:
    row = db.first(
        conn.execute(
            schema.contractor_covers.select().where(
                schema.contractor_covers.c.tenant_id == tenant_id,
                schema.contractor_covers.c.contractor_id == contractor_id,
                schema.contractor_covers.c.id == cover_id,
            )
        )
    )
    if row is None:
        raise ApiError(404, "cover not found")
    return row


def update_cover(conn, user: dict[str, Any], contractor_id: str, cover_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    old = _cover(conn, tenant, contractor_id, cover_id)
    kind = text_value(data, "kind")
    issuer = text_value(data, "issuer")
    number = text_value(data, "number")
    insured = text_value(data, "insured")
    for f, v in (("kind", kind), ("issuer", issuer), ("number", number), ("insured", insured)):
        if not v:
            raise ApiError(422, f"{f} is required", field=f)
    total = as_decimal(data.get("sum"), "sum", places=2, minimum=Decimal("0"))
    currency = (text_value(data, "currency") or "").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ApiError(422, "currency must be a three-letter code", field="currency")
    valid_from, valid_to = _validate_dates(data.get("valid_from"), data.get("valid_to"))
    now = db.now_iso()
    new = {**old, "kind": kind, "issuer": issuer, "number": number, "insured": insured,
           "sum": decimal_text(total), "currency": currency, "valid_from": valid_from, "valid_to": valid_to, "updated_at": now}
    conn.execute(schema.contractor_covers.update().where(schema.contractor_covers.c.id == cover_id).values(
        kind=kind, issuer=issuer, number=number, insured=insured, sum=decimal_text(total),
        currency=currency, valid_from=valid_from, valid_to=valid_to, updated_at=now,
    ))
    for field in ("kind", "issuer", "number", "insured", "sum", "currency", "valid_from", "valid_to"):
        if str(old.get(field)) != str(new.get(field)):
            conn.execute(schema.correction_versions.insert().values(
                id=db.new_id("corr"), tenant_id=tenant, resource_type="contractor_cover", resource_id=cover_id,
                field_name=field, old_value=str(old.get(field) if old.get(field) is not None else ""),
                new_value=str(new.get(field) if new.get(field) is not None else ""),
                reason="cover changed", corrected_by=user["id"], corrected_at=now,
            ))
    status = cover_adapter.cover_status(new, business_today())
    return {
        "cover_id": cover_id, "contractor_id": contractor_id, "kind": kind, "issuer": issuer,
        "number": number, "insured": insured, "sum": float(total), "currency": currency,
        "valid_from": valid_from, "valid_to": valid_to, "status": status, "message": "cover changed",
        "_before": old,
    }


def delete_cover(conn, user: dict[str, Any], contractor_id: str, cover_id: str) -> dict[str, Any]:
    tenant = user["tenant_id"]
    old = _cover(conn, tenant, contractor_id, cover_id)
    conn.execute(schema.contractor_covers.update().where(schema.contractor_covers.c.id == cover_id).values(active=False, updated_at=db.now_iso()))
    return {"deleted": True, "cover_id": cover_id, "message": "cover soft-closed", "_before": old}


def correct_cover(conn, user: dict[str, Any], contractor_id: str, cover_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    old = _cover(conn, tenant, contractor_id, cover_id)
    field = text_value(data, "field_name")
    reason = text_value(data, "reason")
    allowed = ["kind", "issuer", "number", "insured", "sum", "currency", "valid_from", "valid_to", "file"]
    if field not in allowed:
        raise ApiError(422, f"field_name must be one of: {', '.join(allowed)}", field="field_name")
    if not reason:
        raise ApiError(422, "reason is required", field="reason")
    now = db.now_iso()
    if field == "file":
        file_data = require_file(data, "file")
        cover = dict(old)
        out_of_date = date.fromisoformat(cover["valid_to"]) < business_today()
        frow = storage.store_file(
            conn, tenant, file_data["filename"], file_data["content"], file_data.get("content_type"),
            resource_type="contractor_cover", resource_id=cover_id, owner_id=None,
            kind="cover_scan", uploaded_by=user["id"], out_of_date=out_of_date,
            declared_size=file_data.get("declared_size"),
        )
        old_value = old.get("file_id") or ""
        new_value = frow["id"]
        conn.execute(schema.contractor_covers.update().where(schema.contractor_covers.c.id == cover_id).values(file_id=new_value, updated_at=now))
        update_values: dict[str, Any] = {"file_id": new_value}
    else:
        if "new_value" not in data or data["new_value"] is None:
            raise ApiError(422, "new_value is required", field="new_value")
        raw = data["new_value"]
        if field in ("kind", "issuer", "number", "insured"):
            new_value = str(raw).strip()
            if not new_value:
                raise ApiError(422, "new_value is required", field="new_value")
            update_values = {field: new_value}
        elif field == "sum":
            total = as_decimal(raw, "new_value", places=2, minimum=Decimal("0"))
            new_value = decimal_text(total)
            update_values = {"sum": new_value}
        elif field == "currency":
            new_value = str(raw).strip().upper()
            if len(new_value) != 3 or not new_value.isalpha():
                raise ApiError(422, "new_value must be a three-letter currency code", field="new_value")
            update_values = {"currency": new_value}
        elif field in ("valid_from", "valid_to"):
            new_value = as_date(raw, "new_value").isoformat()
            check_from = new_value if field == "valid_from" else old["valid_from"]
            check_to = new_value if field == "valid_to" else old["valid_to"]
            _validate_dates(check_from, check_to)
            update_values = {field: new_value}
        else:
            raise ApiError(422, "field_name is not supported", field="field_name")
        old_value = str(old.get(field) if old.get(field) is not None else "")
    correction_id = db.new_id("corr")
    conn.execute(schema.contractor_covers.update().where(schema.contractor_covers.c.id == cover_id).values(**update_values, updated_at=now))
    conn.execute(schema.correction_versions.insert().values(
        id=correction_id, tenant_id=tenant, resource_type="contractor_cover", resource_id=cover_id,
        field_name=field, old_value=old_value, new_value=str(new_value), reason=reason,
        corrected_by=user["id"], corrected_at=now,
    ))
    alert_service.queue_to_contractor(
        conn, tenant, contractor_id, kind="correction_recorded",
        subject=f"Contractor cover {field} corrected",
        body=f"Cover {cover_id} field {field} was corrected from {old_value!r} to {str(new_value)!r}: {reason}.",
    )
    return {
        "correction_id": correction_id, "cover_id": cover_id, "field_name": field,
        "old_value": old_value, "new_value": str(new_value), "message": "cover corrected",
        "_before": old,
    }


def add_required_cover(user: dict[str, Any], contractor_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    kind = text_value(data, "kind")
    if not kind:
        raise ApiError(422, "kind is required", field="kind")
    if "min_sum" not in data or data.get("min_sum") is None:
        raise ApiError(422, "min_sum is required", field="min_sum")
    min_sum = as_decimal(data.get("min_sum"), "min_sum", places=2, minimum=Decimal("0"))
    currency = (text_value(data, "currency") or "").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ApiError(422, "currency must be a three-letter code", field="currency")
    insured_name = text_value(data, "insured_name")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        get_contractor(conn, tenant, contractor_id)
        rid = db.new_id("reqcover")
        now = db.now_iso()
        conn.execute(schema.required_covers.insert().values(
            id=rid, tenant_id=tenant, contractor_id=contractor_id, kind=kind,
            min_sum=decimal_text(min_sum), currency=currency, insured_name=insured_name,
            created_at=now, created_by=user["id"],
        ))
        return {
            "id": rid, "contractor_id": contractor_id, "kind": kind,
            "min_sum": float(min_sum), "currency": currency, "insured_name": insured_name,
            "message": "required cover set",
        }

    resp, created = db.idempotent_tx(tenant, "POST /contractors/required-covers", key, fn)
    if created:
        log_event(tenant, user["id"], "contractor_cover.required", "contractor", resp["contractor_id"], after=resp, category="create")
    return resp


def withdraw_cover(conn, user: dict[str, Any], contractor_id: str, cover_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    old = _cover(conn, tenant, contractor_id, cover_id)
    reason = text_value(data, "reason")
    if not reason:
        raise ApiError(422, "reason is required", field="reason")
    from_day = as_date(data.get("from_day"), "from_day")
    if not old.get("active"):
        raise ApiError(409, "this cover is already closed")
    now = db.now_iso()
    conn.execute(schema.contractor_covers.update().where(schema.contractor_covers.c.id == cover_id).values(
        withdrawn_from=from_day.isoformat(), withdrawn_reason=reason, updated_at=now,
    ))
    new = {**old, "withdrawn_from": from_day.isoformat(), "withdrawn_reason": reason}
    status = cover_adapter.cover_status(new, business_today())
    subject = f"Contractor cover withdrawn: {old['kind']} {old['number']}"
    body = f"Cover {old['kind']} ({old['number']}) for contractor {contractor_id} was withdrawn from {from_day.isoformat()}: {reason}."
    alert_service.queue_to_office(conn, tenant, kind="contractor_cover_withdrawn", subject=subject, body=body)
    alert_service.queue_to_contractor(conn, tenant, contractor_id, kind="contractor_cover_withdrawn", subject=subject, body=body)
    return {"cover_id": cover_id, "status": status, "message": "cover withdrawn", "_before": old}


def running_out_for_user(conn, user: dict[str, Any], within_days: int) -> dict[str, Any]:
    tenant = user["tenant_id"]
    day = business_today()
    if within_days < 0:
        raise ApiError(422, "within_days must be 0 or more", field="within_days")
    contractor_filter: list[str] | None = None
    if user.get("role") in ("office_manager", "reporting_manager"):
        contractor_filter = None
    elif user.get("role") == "contractor":
        contractor_filter = [user.get("contractor_id")]
    elif user.get("role") == "owner":
        contractor_filter = list(owner_scope.contractor_ids_for_owner(conn, tenant, user.get("owner_id")))
    elif user.get("role") == "technician":
        rows = owner_scope.assigned_work_orders_for(conn, tenant, user)
        contractor_filter = list({w["assigned_contractor_id"] for w in rows if w.get("assigned_contractor_id")})
    else:
        contractor_filter = []
    found = cover_adapter.running_out(conn, tenant, day, within_days, contractor_filter)
    names = {c["id"]: c["name"] for c in db.rows(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant)))}
    covers = []
    for cover in found:
        item = cover_public(conn, cover, day)
        item["contractor_name"] = names.get(cover["contractor_id"])
        item["days_left"] = cover["days_left"]
        covers.append(item)
    return {"covers": covers, "count": len(covers), "message": f"covers running out within {within_days} days"}


def eligible_for_assignment(conn, tenant_id: str, contractor_id: str, day: date | None = None) -> tuple[bool, list[dict[str, Any]]]:
    day = day or business_today()
    return cover_adapter.is_eligible(conn, tenant_id, contractor_id, day)
