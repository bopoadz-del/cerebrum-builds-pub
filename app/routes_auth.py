"""Shop opening, platform-administrator claim, sign-in, sign-out, password
change and one-time reset.

Opening validates SHOP_OPEN_SETUP_CODE; the claim validates PLATFORM_ADMIN_EMAIL
and PLATFORM_ADMIN_SETUP_CODE and makes one administrator only.  Empty, missing
or default proof never opens or claims and never prevents boot.
"""

from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Body, Depends, HTTPException

from app import accounts, audit_log, clock, config, db, notify, security, tenancy
from app.security import CurrentUser, get_current_user

router = APIRouter()
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")


def _email(value: str, field: str = "email") -> str:
    if not _EMAIL.fullmatch(value.strip()):
        raise security.unprocessable(f"Field '{field}' must be an email address")
    return value.strip().lower()


@router.post("/api/shops/open", status_code=201)
def open_shop(payload: dict = Body(...)):
    shop_name = security.required_text(payload, "shop_name")
    manager_name = security.required_text(payload, "manager_name")
    manager_email = _email(security.required_text(payload, "manager_email"), "manager_email")
    manager_password = security.required_text(payload, "manager_password")
    setup_code = security.required_text(payload, "setup_code")
    expected = config.shop_open_code()
    if not expected:
        raise HTTPException(status_code=403, detail="shop opening is not configured: SHOP_OPEN_SETUP_CODE is missing or a placeholder")
    if setup_code != expected:
        raise HTTPException(status_code=403, detail="setup code is not valid")
    try:
        accounts.check_password_bounds(manager_password)
    except accounts.PasswordLengthError as exc:
        raise security.unprocessable(str(exc))
    database = db.get_db()
    if db.one(database, "staff", {"email": manager_email}):
        raise HTTPException(status_code=409, detail="Field 'manager_email' is already registered")
    try:
        person = accounts.register(manager_email, manager_password, name=manager_name, role="manager")
    except accounts.AuthRefused as exc:
        if "already registered" in (exc.reason or "") or exc.code in ("email already registered", "taken"):
            raise HTTPException(status_code=409, detail="Field 'manager_email' is already registered")
        raise security.unprocessable(exc.reason)
    user_id = person["id"]
    shop_id = db.new_id("shop")
    now = clock.now_utc()
    try:
        tenancy.create_shop(shop_id, user_id, shop_name)
    except tenancy.TenancyRefused as exc:
        raise HTTPException(status_code=409, detail=exc.reason)
    database.insert(
        "shops",
        {"shop_id": shop_id, "name": shop_name, "created_at": now, "created_by": user_id, "status": "active"},
    )
    database.insert(
        "staff",
        {
            "user_id": user_id,
            "shop_id": shop_id,
            "name": manager_name,
            "email": manager_email,
            "role": "manager",
            "status": "active",
            "created_at": now,
            "closed_at": None,
            "close_reason": None,
        },
    )
    audit_log.record(shop_id, user_id, "shop.opened", "shop", shop_id, {"name": shop_name})
    return {
        "shop_id": shop_id,
        "manager_user_id": user_id,
        "email": manager_email,
        "name": manager_name,
        "role": "manager",
    }


@router.post("/api/platform/administrators/claim", status_code=201)
def claim_platform_admin(payload: dict = Body(...)):
    admin_email = _email(security.required_text(payload, "admin_email"), "admin_email")
    admin_name = security.required_text(payload, "admin_name")
    admin_password = security.required_text(payload, "admin_password")
    setup_code = security.required_text(payload, "setup_code")
    expected_email = config.platform_admin_email().strip().lower()
    expected_code = config.platform_admin_code()
    if not expected_email or not expected_code:
        raise HTTPException(status_code=403, detail="no first administrator is configured")
    if admin_email != expected_email:
        raise HTTPException(status_code=403, detail="admin_email does not match PLATFORM_ADMIN_EMAIL")
    if setup_code != expected_code:
        raise HTTPException(status_code=403, detail="setup code is not valid")
    try:
        accounts.check_password_bounds(admin_password)
    except accounts.PasswordLengthError as exc:
        raise security.unprocessable(str(exc))
    database = db.get_db()
    if database.count("platform_admins", {}) > 0:
        raise HTTPException(status_code=409, detail="an installation administrator already exists")
    if db.one(database, "staff", {"email": admin_email}):
        raise HTTPException(status_code=409, detail="Field 'admin_email' is already registered")
    try:
        person = accounts.register(admin_email, admin_password, name=admin_name, role="admin")
    except accounts.AuthRefused as exc:
        if "already registered" in (exc.reason or "") or exc.code in ("email already registered", "taken"):
            raise HTTPException(status_code=409, detail="Field 'admin_email' is already registered")
        raise security.unprocessable(exc.reason)
    now = clock.now_utc()
    database.insert(
        "platform_admins",
        {"user_id": person["id"], "email": admin_email, "name": admin_name, "created_at": now},
    )
    audit_log.record("platform", person["id"], "platform.admin_claimed", "platform_admin", person["id"], {"email": admin_email})
    return {"user_id": person["id"], "email": admin_email, "role": "platform_admin"}


@router.post("/api/auth/sign-in")
def sign_in(payload: dict = Body(...)):
    email = security.required_text(payload, "email").lower()
    password = security.required_text(payload, "password")
    try:
        pair = accounts.sign_in(email, password)
    except accounts.AuthRefused as exc:
        if exc.wait_s:
            raise HTTPException(status_code=429, detail=f"{exc.reason} (wait {exc.wait_s} seconds)")
        if exc.code == "account blocked":
            raise HTTPException(status_code=403, detail="this account is closed")
        raise HTTPException(status_code=401, detail=exc.reason)
    token = pair["access_token"]
    try:
        person = accounts.check(token)
    except accounts.AuthRefused:
        raise HTTPException(status_code=401, detail="could not read the new session")
    database = db.get_db()
    staff = db.one(database, "staff", {"user_id": person["id"]})
    if staff is not None:
        if (staff.get("status") or "") != "active":
            raise HTTPException(status_code=403, detail="this account is closed")
        return {
            "access_token": token,
            "refresh_token": pair.get("refresh_token"),
            "user_id": person["id"],
            "shop_id": staff.get("shop_id"),
            "email": staff.get("email") or person.get("email"),
            "name": staff.get("name") or person.get("name"),
            "role": staff.get("role"),
        }
    admin = db.one(database, "platform_admins", {"user_id": person["id"]})
    if admin is not None:
        return {
            "access_token": token,
            "refresh_token": pair.get("refresh_token"),
            "user_id": person["id"],
            "shop_id": None,
            "email": admin.get("email") or person.get("email"),
            "name": admin.get("name") or person.get("name"),
            "role": "platform_admin",
        }
    raise HTTPException(status_code=403, detail="this account is not a member of any shop")


@router.post("/api/auth/sign-out")
def sign_out(user: CurrentUser = Depends(get_current_user)):
    try:
        accounts.sign_out(user.token)
    except accounts.AuthRefused:
        pass
    return {"signed_out": True}


@router.post("/api/auth/change-password")
def change_password(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    current_password = security.required_text(payload, "current_password")
    new_password = security.required_text(payload, "new_password")
    try:
        accounts.check_password_bounds(new_password)
    except accounts.PasswordLengthError as exc:
        raise security.unprocessable(str(exc))
    try:
        result = accounts.change_password(user.token, current_password, new_password)
    except accounts.AuthRefused as exc:
        raise HTTPException(status_code=400, detail=exc.reason)
    ended = int(result.get("ended") or 0)
    audit_log.record(user.shop_id or "platform", user.user_id, "staff.password_changed", "staff", user.user_id, {"sessions_ended": ended})
    return {"changed": True, "sessions_ended": ended}


def _reset_link(token: str) -> str:
    return f"{config.public_url()}/?reset_token={token}"


@router.post("/api/auth/forgot-password")
def forgot_password(payload: dict = Body(...)):
    email = security.required_text(payload, "email").lower()
    message = "If that account exists, a one-time reset link has been sent to its email address."
    try:
        result = accounts.start_reset(email)
    except Exception:  # noqa: BLE001 - never fail the asker, never reveal whether the account exists
        result = {"token": None}
    token = result.get("token") if isinstance(result, dict) else None
    if token:
        database = db.get_db()
        staff = db.one(database, "staff", {"email": email})
        shop_id = staff.get("shop_id") if staff else "platform"
        link = _reset_link(token)
        try:
            notify.send_email_notice(
                shop_id or "platform",
                kind="password_reset",
                to_email=email,
                subject="HireDesk password reset",
                body=(
                    "You asked to reset your HireDesk password. Open this link once to choose a new password: "
                    f"{link}  The link expires in one hour. If you did not ask, ignore this message."
                ),
            )
        except Exception:  # noqa: BLE001
            pass
    return {"accepted": True, "message": message}


@router.post("/api/auth/reset-password")
def reset_password(payload: dict = Body(...)):
    token = security.required_text(payload, "token")
    new_password = security.required_text(payload, "new_password")
    try:
        accounts.check_password_bounds(new_password)
    except accounts.PasswordLengthError as exc:
        raise security.unprocessable(str(exc))
    try:
        accounts.finish_reset(token, new_password)
    except accounts.AuthRefused as exc:
        raise HTTPException(status_code=400, detail=exc.reason)
    return {"changed": True}
