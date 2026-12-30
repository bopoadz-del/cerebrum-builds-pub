"""Customer create, read, list, change, append-only ID photo and close.

Name and phone required, partial writes refused naming the field, every read
scoped to the shop with 404 for another shop.  Any stored upload counts as the
ID photo on file; closed customers stay readable and take no new booking.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app import audit_log, clock, db, files_store, security, uploads
from app.security import CurrentUser, get_current_user

router = APIRouter()
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")


def _customer_or_404(database, shop_id: str, customer_id: str) -> dict:
    row = db.one(database, "customers", {"shop_id": shop_id, "customer_id": customer_id})
    if row is None:
        raise HTTPException(status_code=404, detail="customer not found")
    return row


def _photos(database, shop_id: str, customer_id: str) -> list[dict]:
    rows = database.read("customer_photos", {"shop_id": shop_id, "customer_id": customer_id}, order="id")
    return [
        {
            "file_id": r["file_id"],
            "filename": r.get("filename"),
            "kind": r.get("kind"),
            "is_image": bool(r.get("is_image")),
            "uploaded_by": r.get("uploaded_by"),
            "uploaded_at": r.get("uploaded_at"),
        }
        for r in rows
    ]


def _customer_out(database, shop_id: str, row: dict, with_history: bool = False) -> dict:
    photos = database.read("customer_photos", {"shop_id": shop_id, "customer_id": row["customer_id"]}, order="id")
    current = row.get("current_id_photo_file_id")
    out = {
        "customer_id": row["customer_id"],
        "name": row.get("name"),
        "phone": row.get("phone"),
        "email": row.get("email"),
        "status": row.get("status"),
        "has_id_photo": bool(current or photos),
        "id_photo_file_id": current,
        "current_id_photo_file_id": current,
    }
    if with_history:
        out["id_photos"] = [
            {
                "file_id": r["file_id"],
                "filename": r.get("filename"),
                "kind": r.get("kind"),
                "is_image": bool(r.get("is_image")),
                "uploaded_by": r.get("uploaded_by"),
                "uploaded_at": r.get("uploaded_at"),
            }
            for r in photos
        ]
    return out


async def _form_and_optional_file(request: Request, file_field: str):
    form = await request.form()
    data = {k: v for k, v in form.items() if not hasattr(v, "read")}
    upload = form.get(file_field)
    if upload is not None and not hasattr(upload, "read"):
        upload = None
    return data, upload


@router.post("/api/customers", status_code=201)
async def create_customer(request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "customers.manage")
    data, id_photo = await _form_and_optional_file(request, "id_photo")
    name = security.required_text(data, "name")
    phone = security.required_text(data, "phone")
    email = security.optional_text(data, "email")
    if email is not None and not _EMAIL.fullmatch(email):
        raise security.unprocessable("Field 'email' must be an email address")
    customer_id = db.new_id("cus")
    stored = None
    if id_photo is not None:
        content = await id_photo.read()
        if content:
            stored = files_store.store_bytes(shop_id, content, getattr(id_photo, "filename", "id-photo"), {"customer_id": customer_id})
    now = clock.now_utc()
    database = db.get_db()
    database.insert(
        "customers",
        {
            "customer_id": customer_id,
            "shop_id": shop_id,
            "name": name,
            "phone": phone,
            "email": email,
            "status": "active",
            "current_id_photo_file_id": stored["file_id"] if stored else None,
            "created_at": now,
            "created_by": user.user_id,
            "updated_at": now,
            "closed_at": None,
            "close_reason": None,
        },
    )
    if stored:
        database.insert(
            "customer_photos",
            {
                "photo_id": db.new_id("cph"),
                "shop_id": shop_id,
                "customer_id": customer_id,
                "file_id": stored["file_id"],
                "filename": stored["filename"],
                "content_type": stored["content_type"],
                "kind": stored["kind"],
                "is_image": stored["is_image"],
                "size": stored["size"],
                "sha256": stored["sha256"],
                "uploaded_by": user.user_id,
                "uploaded_at": now,
            },
        )
    audit_log.record(shop_id, user.user_id, "customer.created", "customer", customer_id, {"name": name, "phone": phone})
    row = _customer_or_404(database, shop_id, customer_id)
    return _customer_out(database, shop_id, row)


@router.get("/api/customers")
def list_customers(q: str | None = None, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "customers.read")
    database = db.get_db()
    rows = database.read("customers", {"shop_id": shop_id}, order="id")
    term = (q or "").strip().lower()
    out = []
    for row in rows:
        if term and not (
            term in (row.get("name") or "").lower()
            or term in (row.get("phone") or "").lower()
            or term in (row.get("email") or "").lower()
        ):
            continue
        out.append(_customer_out(database, shop_id, row))
    return {"customers": out, "count": len(out)}


@router.get("/api/customers/{customer_id}")
def read_customer(customer_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "customers.read")
    database = db.get_db()
    row = _customer_or_404(database, shop_id, customer_id)
    return _customer_out(database, shop_id, row, with_history=True)


@router.patch("/api/customers/{customer_id}")
def change_customer(customer_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "customers.manage")
    database = db.get_db()
    row = _customer_or_404(database, shop_id, customer_id)
    name = security.required_text(payload, "name")
    phone = security.required_text(payload, "phone")
    email = security.optional_text(payload, "email")
    if email is not None and not _EMAIL.fullmatch(email):
        raise security.unprocessable("Field 'email' must be an email address")
    changes = {}
    if row.get("name") != name:
        changes["name"] = [row.get("name"), name]
    if row.get("phone") != phone:
        changes["phone"] = [row.get("phone"), phone]
    if (row.get("email") or None) != (email or None):
        changes["email"] = [row.get("email"), email]
    now = clock.now_utc()
    database.update(
        "customers",
        {"name": name, "phone": phone, "email": email, "updated_at": now},
        {"shop_id": shop_id, "customer_id": customer_id},
    )
    for field, (old, new) in changes.items():
        audit_log.record(
            shop_id,
            user.user_id,
            "customer.changed",
            "customer",
            customer_id,
            {"field": field, "old": old, "new": new},
        )
    return {"customer_id": customer_id, "name": name, "phone": phone, "email": email}


@router.post("/api/customers/{customer_id}/id-photos")
async def add_id_photo(customer_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "customers.manage")
    database = db.get_db()
    _customer_or_404(database, shop_id, customer_id)
    data, photo = await _form_and_optional_file(request, "photo")
    if photo is None:
        raise security.unprocessable("Field 'photo' is required")
    content = await photo.read()
    if not content:
        raise security.unprocessable("Field 'photo' is required")
    stored = files_store.store_bytes(shop_id, content, getattr(photo, "filename", "id-photo"), {"customer_id": customer_id})
    now = clock.now_utc()
    database.insert(
        "customer_photos",
        {
            "photo_id": db.new_id("cph"),
            "shop_id": shop_id,
            "customer_id": customer_id,
            "file_id": stored["file_id"],
            "filename": stored["filename"],
            "content_type": stored["content_type"],
            "kind": stored["kind"],
            "is_image": stored["is_image"],
            "size": stored["size"],
            "sha256": stored["sha256"],
            "uploaded_by": user.user_id,
            "uploaded_at": now,
        },
    )
    database.update(
        "customers",
        {"current_id_photo_file_id": stored["file_id"], "updated_at": now},
        {"shop_id": shop_id, "customer_id": customer_id},
    )
    audit_log.record(shop_id, user.user_id, "customer.id_photo_added", "customer", customer_id, {"file_id": stored["file_id"]})
    return {"customer_id": customer_id, "file_id": stored["file_id"], "is_image": stored["is_image"], "added_at": now}


@router.post("/api/customers/{customer_id}/close")
def close_customer(customer_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "customers.manage")
    reason = security.required_text(payload, "reason")
    database = db.get_db()
    row = _customer_or_404(database, shop_id, customer_id)
    if (row.get("status") or "") == "closed":
        raise HTTPException(status_code=409, detail="this customer is already closed")
    now = clock.now_utc()
    database.update(
        "customers",
        {"status": "closed", "closed_at": now, "close_reason": reason},
        {"shop_id": shop_id, "customer_id": customer_id},
    )
    audit_log.record(shop_id, user.user_id, "customer.closed", "customer", customer_id, {"reason": reason})
    return {"customer_id": customer_id, "status": "closed"}
