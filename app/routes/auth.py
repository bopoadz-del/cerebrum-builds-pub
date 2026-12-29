"""First administrator, sign-in, sign-out, reset, change password and site-team switch."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Request

from .. import clock, config
from .. import db as dbmod
from ..adapters import multi_tenant_rbac as rbac_adapter
from ..adapters import user_auth as auth_adapter
from ..adapters import email as email_adapter
from ..adapters import notification as notif_adapter
from ..errors import bad_value, conflict, forbidden, missing, not_found, require_fields, require_text, unauthorized
from ..security import Context, get_context
from .. import sessions as sessmod
from ..services import audit_service, records

router = APIRouter()


@router.post("/api/auth/first-admin")
def first_admin(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    require_fields(body, ("email", "password", "name", "setup_code", "site_team_name"))
    email = require_text(body.get("email"), "email").lower()
    name = require_text(body.get("name"), "name")
    team_name = require_text(body.get("site_team_name"), "site_team_name")
    setup_code = body.get("setup_code")
    password = records.check_password(body.get("password"), "password")
    if not isinstance(setup_code, str) or not setup_code.strip():
        raise bad_value("setup_code", "the one-time setup code is required")
    configured_email = config.first_admin_email()
    configured_code = config.first_admin_setup_code()
    if not configured_email or not config.setup_code_is_valid(configured_code):
        raise bad_value("setup_code", "the first administrator is not enabled: set FIRST_ADMIN_EMAIL and a long random FIRST_ADMIN_SETUP_CODE")
    if not hmac.compare_digest(email, configured_email.lower()):
        raise bad_value("email", "the first administrator details do not match the deploy settings")
    if not hmac.compare_digest(setup_code.strip(), configured_code.strip()):
        raise bad_value("setup_code", "the first administrator setup code is wrong")
    db = dbmod.ensure_initialized()
    existing = db.read("users", {"role": "administrator"}, limit=1)
    if existing:
        raise conflict("the first administrator has already been created")
    if db.read("users", limit=1):
        raise conflict("the first administrator has already been created")
    person = auth_adapter.register(email, password, name, "administrator")
    user_id = person["id"]
    now = clock.now_utc()
    team_id = db.insert("site_teams", {"name": team_name, "rbac_tenant": None, "created_at": now})
    db.update("site_teams", {"rbac_tenant": rbac_adapter.rbac_tenant(team_id)}, {"id": team_id})
    db.insert("users", {
        "user_id": user_id, "email": email, "name": name, "role": "administrator",
        "active": True, "created_at": now,
    })
    db.insert("memberships", {
        "user_id": user_id, "site_team_id": team_id, "role": "administrator",
        "active": True, "created_at": now,
    })
    try:
        rbac_adapter.create_tenant(team_id, user_id, team_name)
    except HTTPException:
        pass
    notif_adapter.ensure_default_email(team_id, user_id, email)
    audit_service.log_event(team_id, user_id, "site_team.created", resource_type="site_team", resource_id=team_id,
                            details={"name": team_name})
    return {"user_id": user_id, "site_team_id": team_id, "role": "administrator", "email": email}


@router.post("/api/auth/sign-in")
def sign_in(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    require_fields(body, ("email", "password"))
    email = require_text(body.get("email"), "email")
    password = body.get("password")
    if not isinstance(password, str) or not password:
        raise missing("password")
    result = auth_adapter.sign_in(email, password, device=str(body.get("device") or ""))
    token = result.get("access_token")
    if not token:
        raise unauthorized("sign in failed")
    db = dbmod.ensure_initialized()
    person = auth_adapter.who(token)
    user_id = person["id"]
    users = db.read("users", {"user_id": user_id}, limit=1)
    if not users:
        raise unauthorized("sign in is required")
    user = users[0]
    if not user.get("active"):
        raise forbidden("this account is closed")
    memberships = db.read("memberships", {"user_id": user_id, "active": True}, order="id")
    if not memberships:
        raise forbidden("you are not a member of any site team")
    membership = memberships[0]
    sessmod.create_session(db, user_id, token, result.get("session") or "", membership["site_team_id"])
    notif_adapter.ensure_default_email(membership["site_team_id"], user_id, user.get("email") or person.get("email") or "")
    return {
        "access_token": token,
        "refresh_token": result.get("refresh_token"),
        "expires_in": result.get("expires_in"),
        "user_id": user_id,
        "role": membership.get("role"),
        "site_team_id": membership["site_team_id"],
        "name": user.get("name") or person.get("name") or "",
        "email": user.get("email") or person.get("email") or "",
    }


@router.post("/api/auth/forgot-password")
def forgot_password(background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    require_fields(body, ("email",))
    email = require_text(body.get("email"), "email")
    same = "If that address has an account, a one-time reset link has been sent to it."
    result = auth_adapter.start_reset(email)
    token = result.get("token")
    held = result.get("email") or email
    if token:
        link = f"{config.public_base_url()}/?reset_token={token}"
        subject = "Reset your CON101 password"
        text = (
            "A password reset was requested for your CON101 account.\n\n"
            f"Open this link to set a new password (it works once): {link}\n\n"
            "If you did not ask for this, ignore this message."
        )
        background_tasks.add_task(email_adapter.send_email, held, subject, text)
    return {"message": same}


@router.post("/api/auth/reset-password")
def reset_password(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    require_fields(body, ("token", "new_password"))
    token = require_text(body.get("token"), "token")
    new_password = records.check_password(body.get("new_password"), "new_password")
    result = auth_adapter.finish_reset(token, new_password)
    return {"changed": bool(result.get("changed", True))}


@router.post("/api/auth/sign-out")
def sign_out(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    try:
        auth_adapter.sign_out(ctx.token)
    except HTTPException:
        pass
    db = dbmod.ensure_initialized()
    sessmod.clear_token(db, ctx.token)
    return {"signed_out": True}


@router.post("/api/auth/change-password")
def change_password(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("old_password", "new_password"))
    old_password = body.get("old_password")
    if not isinstance(old_password, str) or not old_password:
        raise missing("old_password")
    new_password = records.check_password(body.get("new_password"), "new_password")
    result = auth_adapter.change_password(ctx.token, old_password, new_password)
    db = dbmod.ensure_initialized()
    sessmod.clear_user_sessions(db, ctx.user_id, keep_token=ctx.token)
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "user.change_password", resource_type="user", resource_id=ctx.user_id)
    return {"changed": bool(result.get("changed", True)), "sessions_ended": int(result.get("ended") or 0)}


@router.post("/api/auth/switch-site-team")
def switch_site_team(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("site_team_id",))
    team_id = records.to_int(body.get("site_team_id"), "site_team_id")
    db = dbmod.ensure_initialized()
    rows = db.read("memberships", {"user_id": ctx.user_id, "site_team_id": team_id, "active": True}, limit=1)
    if not rows:
        raise not_found("site team")
    sessmod.set_team(db, ctx.token, team_id)
    user = db.read("users", {"user_id": ctx.user_id}, limit=1)
    if user:
        notif_adapter.ensure_default_email(team_id, ctx.user_id, user[0].get("email") or ctx.email)
    return {"site_team_id": team_id, "role": rows[0].get("role")}
