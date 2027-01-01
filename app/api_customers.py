"""The shop's customers: name, phone and an ID photo kept exactly as uploaded, corrected with the old value kept."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Form, Header, UploadFile

from . import audit, booking_rules, clock, files, money, store, validators
from .errors import Conflict, Forbidden, Invalid, NotFound
from .correction_service import _correction

router = APIRouter()


def _caller(authorization: str | None):
    from . import deps
    return deps.caller_from_header(authorization)


def shortfall_of(shop_id: str, customer_id: str) -> tuple[str, str]:
    rows = store.get().read("bookings", {"shop_id": shop_id, "customer_id": customer_id})
    owed = money.ZERO
    for row in rows:
        if (row.get("shortfall_state") or "none") == "owed":
            owed = owed + money.as_decimal(row.get("shortfall_owed") or money.ZERO)
    owed = money.quantize(owed)
    return money.text(owed), ("owed" if owed > 0 else "none")


def customer_reply(row: dict, shop_id: str) -> dict:
    owed, state = shortfall_of(shop_id, row["customer_id"])
    return {
        "customer_id": row["customer_id"],
        "name": row["name"],
        "phone": row["phone"],
        "email": row.get("email"),
        "state": row["state"],
        "has_id_photo": bool(row.get("id_photo_file_id")),
        "id_photo_file_id": row.get("id_photo_file_id"),
        "shortfall_owed": owed,
        "shortfall_state": state,
    }


def _get(shop_id: str, customer_id: str) -> dict:
    rows = store.get().read("customers", {"shop_id": shop_id, "customer_id": customer_id}, limit=1)
    if not rows:
        raise NotFound("there is no such customer in this shop")
    return rows[0]


@router.get("/api/customers")
async def list_customers(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("customers.read")
    rows = store.get().read("customers", {"shop_id": caller.shop_id}, order="id")
    return {"customers": [customer_reply(row, caller.shop_id) for row in rows]}


@router.post("/api/customers")
async def post_customer(name: str | None = Form(None), phone: str | None = Form(None), email: str | None = Form(None),
                        id_photo: UploadFile | None = File(None), authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("customers.write", "only counter staff or the manager keeps customer records")
    data = {"name": name, "phone": phone, "email": email}
    clean_name = validators.req_text(data, "name", max_len=255)
    clean_phone = validators.req_text(data, "phone", max_len=60)
    clean_email = validators.email_or_none(data, "email")
    if id_photo is None or not getattr(id_photo, "filename", None):
        raise Invalid("id_photo is required", field="id_photo")
    raw = id_photo.file.read()
    if not raw:
        raise Invalid("id_photo is required", field="id_photo")
    shop_id = caller.shop_id
    customer_id = uuid.uuid4().hex
    stored = files.store_bytes(shop_id, "customer_id_photo", customer_id, id_photo.filename, raw, caller.user_id)
    now = clock.now()
    row = {
        "customer_id": customer_id, "shop_id": shop_id, "name": clean_name, "phone": clean_phone,
        "email": clean_email, "state": "active", "id_photo_file_id": stored["file_id"],
        "created_at": now, "created_by": caller.user_id, "updated_at": now,
        "removed_at": None, "removed_by": None,
    }
    store.get().insert("customers", row)
    audit.record(shop_id, caller.user_id, "customer.created", resource_type="customer", resource_id=customer_id,
                 details={"name": clean_name, "id_photo_file_id": stored["file_id"]})
    return {
        "customer_id": customer_id,
        "name": clean_name,
        "phone": clean_phone,
        "email": clean_email,
        "state": "active",
        "id_photo_file_id": stored["file_id"],
    }


@router.get("/api/customers/{customer_id}")
async def get_customer(customer_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("customers.read")
    row = _get(caller.shop_id, customer_id)
    return customer_reply(row, caller.shop_id)


@router.patch("/api/customers/{customer_id}")
async def patch_customer(customer_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("customers.write", "only counter staff or the manager keeps customer records")
    data = validators.as_object(body)
    name = validators.req_text(data, "name", max_len=255)
    phone = validators.req_text(data, "phone", max_len=60)
    reason = validators.req_text(data, "reason", max_len=500)
    email = validators.email_or_none(data, "email") if ("email" in data) else None
    shop_id = caller.shop_id
    row = _get(shop_id, customer_id)
    if row["state"] == "removed":
        raise Conflict("this customer was removed; a removed record is final")
    now = clock.now()
    changes = []
    if name != row["name"]:
        changes.append(("name", row["name"], name))
    if phone != row["phone"]:
        changes.append(("phone", row["phone"], phone))
    if "email" in data and (email or None) != (row.get("email") or None):
        changes.append(("email", row.get("email"), email))
    values = {"name": name, "phone": phone, "email": email if "email" in data else row.get("email"), "updated_at": now}
    with store.transaction() as t:
        fresh = t.read("customers", {"shop_id": shop_id, "customer_id": customer_id}, limit=1)
        if not fresh:
            raise NotFound("there is no such customer in this shop")
        t.update("customers", values, {"shop_id": shop_id, "customer_id": customer_id})
    for field_name, old_value, new_value in changes:
        _correction(shop_id, entity_type="customer", entity_id=customer_id, booking_id=None, field_name=field_name,
                    old_value=None if old_value is None else str(old_value),
                    new_value=None if new_value is None else str(new_value), reason=reason, who=caller.user_id, now=now)
    audit.record(shop_id, caller.user_id, "customer.corrected", resource_type="customer", resource_id=customer_id,
                 details={"reason": reason, "changes": [{"field": f, "old": o, "new": n} for f, o, n in changes]})
    return {"customer_id": customer_id, "name": name, "phone": phone,
            "email": values["email"], "state": row["state"]}


@router.delete("/api/customers/{customer_id}")
async def delete_customer(customer_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager removes a customer")
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("customers", {"shop_id": shop_id, "customer_id": customer_id}, limit=1)
        if not rows:
            raise NotFound("there is no such customer in this shop")
        row = rows[0]
        if row["state"] == "removed":
            raise Conflict("this customer was already removed; removal is final")
        bookings = t.read("bookings", {"shop_id": shop_id, "customer_id": customer_id})
        open_hire = [b for b in bookings if b["state"] in booking_rules.ACTIVE_BOOKING_STATES]
        if open_hire:
            raise Conflict(f"a customer is not removed while a booking or an open hire stands: {open_hire[0]['booking_id']} is {open_hire[0]['state']}")
        owed = [b for b in bookings if (b.get("shortfall_state") or "none") == "owed"]
        if owed:
            raise Conflict(f"a customer is not removed while a shortfall owed stands: {owed[0]['booking_id']} owes {money.text(owed[0].get('shortfall_owed') or 0)}")
        t.update("customers", {"state": "removed", "removed_at": now, "removed_by": caller.user_id, "updated_at": now},
                 {"shop_id": shop_id, "customer_id": customer_id})
    audit.record(shop_id, caller.user_id, "customer.removed", resource_type="customer", resource_id=customer_id, details={})
    return {"customer_id": customer_id, "state": "removed"}


@router.post("/api/customers/{customer_id}/id-photo")
async def post_id_photo(customer_id: str, id_photo: UploadFile | None = File(None),
                        authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("customers.write", "only counter staff or the manager keeps customer records")
    if id_photo is None or not getattr(id_photo, "filename", None):
        raise Invalid("id_photo is required", field="id_photo")
    raw = id_photo.file.read()
    if not raw:
        raise Invalid("id_photo is required", field="id_photo")
    shop_id = caller.shop_id
    row = _get(shop_id, customer_id)
    if row["state"] == "removed":
        raise Conflict("this customer was removed; a removed record is final")
    now = clock.now()
    stored = files.store_bytes(shop_id, "customer_id_photo", customer_id, id_photo.filename, raw, caller.user_id)
    old_file = row.get("id_photo_file_id")
    store.get().update("customers", {"id_photo_file_id": stored["file_id"], "updated_at": now},
                       {"shop_id": shop_id, "customer_id": customer_id})
    _correction(shop_id, entity_type="customer", entity_id=customer_id, booking_id=None, field_name="id_photo",
                old_value=old_file, new_value=stored["file_id"], reason="ID photo replaced", who=caller.user_id, now=now,
                old_file_id=old_file, new_file_id=stored["file_id"])
    audit.record(shop_id, caller.user_id, "customer.id_photo_replaced", resource_type="customer",
                 resource_id=customer_id, details={"old_file_id": old_file, "new_file_id": stored["file_id"]})
    return {
        "file_id": stored["file_id"],
        "customer_id": customer_id,
        "detected_kind": stored["detected_kind"],
        "safe_to_display": stored["safe_to_display"],
        "size": stored["size"],
    }
