from __future__ import annotations

from fastapi import APIRouter, Request

from app import config, schema
from app.errors import ApiError, read_payload, require_fields, validate_fixed, text_value
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import auth_adapter, database_adapter as db, email_adapter
from app.adapters.rbac_adapter import find_profile_by_email

router = APIRouter()


def _audit_login(user: dict, action: str) -> None:
    try:
        log_event(user["tenant_id"], user["id"], action, "user", user["id"], after={"email": user["email"], "role": user["role"]}, category="account")
    except Exception:  # noqa: BLE001
        pass


@router.post("/auth/login")
async def login(request: Request):
    data = await read_payload(request)
    require_fields(data, ["email", "password"])
    email = text_value(data, "email")
    password = data.get("password")
    pair = auth_adapter.sign_in(email, password)
    person = pair["user"]
    with db.connect() as conn:
        profile = find_profile_by_email(conn, email)
    if profile is None or profile["id"] != person["id"]:
        raise ApiError(401, "this sign-in has no product profile")
    if profile.get("blocked"):
        raise ApiError(403, "this account is blocked")
    user = {**profile, "token": pair["access_token"]}
    _audit_login(user, "user.login")
    return {
        "access_token": pair["access_token"],
        "refresh_token": pair["refresh_token"],
        "token_type": "Bearer",
        "expires_in": int(pair["expires_in"]),
        "user_id": profile["id"],
        "role": profile["role"],
        "tenant_id": profile["tenant_id"],
        "message": "signed in",
    }


@router.post("/auth/logout")
async def logout(request: Request):
    user = current_user(request)
    auth_adapter.sign_out(user["token"])
    _audit_login(user, "user.logout")
    return {"logged_out": True, "message": "signed out"}


@router.post("/auth/change-password")
async def change_password(request: Request):
    user = current_user(request)
    data = await read_payload(request)
    require_fields(data, ["old_password", "new_password"])
    result = auth_adapter.change_password(user["token"], data["old_password"], data["new_password"])
    ended = int(result.get("ended") or 0)
    _audit_login(user, "user.change_password")
    return {
        "changed": True,
        "ended_sessions": ended,
        "message": "password changed; every other sign-in of this person was ended",
    }


@router.post("/auth/forgot-password")
async def forgot_password(request: Request):
    data = await read_payload(request)
    require_fields(data, ["email"])
    email = text_value(data, "email")
    reset = auth_adapter.start_reset(email)
    token = reset.get("token")
    if token:
        with db.connect() as conn:
            profile = find_profile_by_email(conn, email)
        base = config.public_base_url()
        link = f"{base}/?reset_token={token}"
        subject = "Reset your Building Maintenance Platform password"
        body = (
            f"A one-time password reset link was requested for {email}.\n\n"
            f"Open: {link}\n\n"
            "The link works once and ends every session of this account. If you did not ask for it, ignore this message."
        )
        email_adapter.send_email(email, subject, body)
        if profile:
            try:
                log_event(profile["tenant_id"], profile["id"], "user.password_reset_requested", "user", profile["id"], after={"email": email}, category="account")
            except Exception:  # noqa: BLE001
                pass
    return {
        "sent": True,
        "message": "If an account with that e-mail exists, a one-time reset link has been sent to it. The token is never returned here.",
    }


@router.post("/auth/reset-password")
async def reset_password(request: Request):
    """Complete a one-time reset from the token carried by the e-mailed link."""
    data = await read_payload(request)
    token = data.get("token") or data.get("reset_token")
    if not token or not str(token).strip():
        raise ApiError(422, "token is required", field="token")
    require_fields(data, ["new_password"])
    result = auth_adapter.finish_reset(str(token).strip(), data["new_password"])
    ended = int(result.get("ended") or 0)
    return {
        "changed": True,
        "ended_sessions": ended,
        "message": "password reset; every session of this account was ended. Sign in with the new password.",
    }
