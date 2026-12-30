"""Shop manager adds members, changes roles, closes accounts without deleting
their records and without closing the last manager, and starts a reset; only
a person already holding the role right may grant it."""

from __future__ import annotations

import re

from fastapi import APIRouter, Body, Depends, HTTPException

from app import accounts, audit_log, clock, config, db, notify, security, tenancy
from app.security import CurrentUser, get_current_user

router = APIRouter()
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")


def _email(value: str) -> str:
    if not _EMAIL.fullmatch(value.strip()):
        raise security.unprocessable("Field 'email' must be an email address")
    return value.strip().lower()


def _staff_row(database, shop_id: str, user_id: str) -> dict:
    row = db.one(database, "staff", {"shop_id": shop_id, "user_id": user_id})
    if row is None:
        raise HTTPException(status_code=404, detail="staff member not found")
    return row


def _active_managers(database, shop_id: str) -> int:
    return database.count("staff", {"shop_id": shop_id, "role": "manager", "status": "active"})


@router.post("/api/staff", status_code=201)
def add_staff(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "staff.manage")
    name = security.required_text(payload, "name")
    email = _email(security.required_text(payload, "email"))
    role = security.fixed_choice(payload.get("role"), "role", tenancy.ROLES)
    password = security.required_text(payload, "password")
    try:
        accounts.check_password_bounds(password)
    except accounts.PasswordLengthError as exc:
        raise security.unprocessable(str(exc))
    database = db.get_db()
    if db.one(database, "staff", {"email": email}):
        raise HTTPException(status_code=409, detail="Field 'email' is already registered")
    try:
        person = accounts.register(email, password, name=name, role=role)
    except accounts.AuthRefused as exc:
        if "already registered" in (exc.reason or "") or exc.code in ("email already registered", "taken"):
            raise HTTPException(status_code=409, detail="Field 'email' is already registered")
        raise security.unprocessable(exc.reason)
    new_user_id = person["id"]
    try:
        tenancy.add_member(shop_id, new_user_id, role, asked_by=user.user_id)
    except tenancy.TenancyRefused as exc:
        raise HTTPException(status_code=403 if exc.code in (403, 404) else 409, detail=exc.reason)
    now = clock.now_utc()
    database.insert(
        "staff",
        {
            "user_id": new_user_id,
            "shop_id": shop_id,
            "name": name,
            "email": email,
            "role": role,
            "status": "active",
            "created_at": now,
            "closed_at": None,
            "close_reason": None,
        },
    )
    audit_log.record(shop_id, user.user_id, "staff.added", "staff", new_user_id, {"email": email, "role": role})
    return {"user_id": new_user_id, "name": name, "email": email, "role": role, "status": "active"}


@router.get("/api/staff")
def list_staff(user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_shop(user)
    database = db.get_db()
    rows = database.read("staff", {"shop_id": shop_id}, order="created_at")
    staff = [
        {
            "user_id": r["user_id"],
            "name": r.get("name"),
            "email": r.get("email"),
            "role": r.get("role"),
            "status": r.get("status"),
            "created_at": r.get("created_at"),
            "closed_at": r.get("closed_at"),
        }
        for r in rows
    ]
    return {"staff": staff, "count": len(staff)}


@router.patch("/api/staff/{user_id}/role")
def change_staff_role(user_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "staff.manage")
    role = security.fixed_choice(payload.get("role"), "role", tenancy.ROLES)
    database = db.get_db()
    target = _staff_row(database, shop_id, user_id)
    if (target.get("status") or "") != "active":
        raise HTTPException(status_code=409, detail="this account is closed and cannot be changed")
    old_role = target.get("role")
    if old_role == "manager" and role != "manager":
        if _active_managers(database, shop_id) <= 1:
            raise HTTPException(status_code=409, detail="the last manager cannot be taken out of the manager role")
    try:
        tenancy.change_member(shop_id, user_id, role, asked_by=user.user_id)
    except tenancy.TenancyRefused as exc:
        raise HTTPException(status_code=403 if exc.code in (403, 404) else 409, detail=exc.reason)
    try:
        accounts.set_role(user_id, role)
    except accounts.AuthRefused:
        pass
    database.update("staff", {"role": role}, {"shop_id": shop_id, "user_id": user_id})
    audit_log.record(shop_id, user.user_id, "staff.role_changed", "staff", user_id, {"old_role": old_role, "new_role": role})
    return {"user_id": user_id, "role": role, "status": target.get("status")}


@router.post("/api/staff/{user_id}/close")
def close_staff(user_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "staff.manage")
    reason = security.required_text(payload, "reason")
    database = db.get_db()
    target = _staff_row(database, shop_id, user_id)
    if (target.get("status") or "") == "closed":
        raise HTTPException(status_code=409, detail="this account is already closed")
    if target.get("role") == "manager" and _active_managers(database, shop_id) <= 1:
        raise HTTPException(status_code=409, detail="the last manager of a shop cannot be closed")
    now = clock.now_utc()
    database.update(
        "staff",
        {"status": "closed", "closed_at": now, "close_reason": reason},
        {"shop_id": shop_id, "user_id": user_id},
    )
    try:
        accounts.block(user_id)
    except accounts.AuthRefused:
        pass
    audit_log.record(shop_id, user.user_id, "staff.closed", "staff", user_id, {"reason": reason})
    return {"user_id": user_id, "status": "closed", "closed_at": now}


@router.post("/api/staff/{user_id}/password-reset")
def start_password_reset(user_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "staff.manage")
    database = db.get_db()
    target = _staff_row(database, shop_id, user_id)
    message = "If that account exists, a one-time reset link has been sent to its email address."
    if (target.get("status") or "") == "active":
        try:
            result = accounts.start_reset(target.get("email") or "")
        except Exception:  # noqa: BLE001 - never fail the manager, never reveal a token
            result = {"token": None}
        token = result.get("token") if isinstance(result, dict) else None
        if token:
            link = f"{config.public_url()}/?reset_token={token}"
            try:
                notify.send_email_notice(
                    shop_id,
                    kind="password_reset",
                    to_email=target.get("email"),
                    subject="HireDesk password reset",
                    body=(
                        "A shop manager started a password reset for your HireDesk account. "
                        f"Open this link once to choose a new password: {link}  The link expires in one hour."
                    ),
                )
            except Exception:  # noqa: BLE001
                pass
    audit_log.record(shop_id, user.user_id, "staff.password_reset_started", "staff", user_id, {})
    return {"accepted": True, "message": message}
