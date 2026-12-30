"""Site team people: create, list by name, change role and close an account without losing records."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from .. import clock
from .. import db as dbmod
from ..adapters import multi_tenant_rbac as rbac_adapter
from ..adapters import notification as notif_adapter
from ..adapters import user_auth as auth_adapter
from ..errors import bad_value, conflict, forbidden, missing, not_found, require_fields, require_text
from ..security import DECIDING_ROLES, ROLES, Context, active_members, get_context, require_administrator
from .. import sessions as sessmod
from ..services import audit_service, records

router = APIRouter()


@router.post("/api/users")
def create_user(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_administrator(ctx)
    require_fields(body, ("email", "password", "name", "role"))
    email = require_text(body.get("email"), "email").lower()
    name = require_text(body.get("name"), "name")
    role = require_text(body.get("role"), "role")
    if role not in ROLES:
        raise bad_value("role", f"must be one of {', '.join(ROLES)}")
    if role in ("inspector", "quality_engineer") and ctx.role != role:
        raise forbidden(f"the role {role} may be given only by somebody who holds it")
    password = records.check_password(body.get("password"), "password")
    db = dbmod.ensure_initialized()
    person = auth_adapter.register(email, password, name, role)
    user_id = person["id"]
    now = clock.now_utc()
    db.insert("users", {
        "user_id": user_id, "email": email, "name": name, "role": role,
        "active": True, "created_at": now,
    })
    db.insert("memberships", {
        "user_id": user_id, "site_team_id": ctx.site_team_id, "role": role,
        "active": True, "created_at": now,
    })
    try:
        rbac_adapter.add_member(ctx.site_team_id, user_id, role, ctx.user_id)
    except Exception:
        pass
    notif_adapter.ensure_default_email(ctx.site_team_id, user_id, email)
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "user.created", resource_type="user", resource_id=user_id,
                            details={"email": email, "name": name, "role": role})
    return {"user_id": user_id, "email": email, "role": role}


@router.get("/api/users")
def list_users(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    people = active_members(db, ctx.site_team_id)
    people.sort(key=lambda p: (p.get("name") or "").lower())
    out = [{"user_id": p["user_id"], "name": p["name"], "email": p["email"], "role": p["role"]} for p in people]
    return {"users": out, "count": len(out)}


@router.patch("/api/users/{user_id}/role")
def change_role(user_id: str, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_administrator(ctx)
    require_fields(body, ("role",))
    new_role = require_text(body.get("role"), "role")
    if new_role not in ROLES:
        raise bad_value("role", f"must be one of {', '.join(ROLES)}")
    db = dbmod.ensure_initialized()
    memberships = db.read("memberships", {"user_id": user_id, "site_team_id": ctx.site_team_id, "active": True}, limit=1)
    if not memberships:
        raise not_found("person")
    current_role = memberships[0].get("role")
    if new_role in ("inspector", "quality_engineer") and ctx.role != new_role:
        raise forbidden(f"the role {new_role} may be given only by somebody who holds it")
    if current_role == "administrator" and new_role != "administrator":
        admins = [p for p in active_members(db, ctx.site_team_id) if p["role"] == "administrator"]
        if len(admins) <= 1:
            raise conflict("the last administrator is kept: make another administrator first")
    db.update("users", {"role": new_role}, {"user_id": user_id})
    db.update("memberships", {"role": new_role}, {"id": memberships[0]["id"]})
    try:
        auth_adapter.set_role(user_id, new_role)
    except Exception:
        pass
    try:
        rbac_adapter.change_member(ctx.site_team_id, user_id, new_role, ctx.user_id)
    except Exception:
        pass
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "user.role_changed", resource_type="user", resource_id=user_id,
                            details={"from_role": current_role, "to_role": new_role})
    return {"user_id": user_id, "role": new_role}


@router.post("/api/users/{user_id}/close")
def close_user(user_id: str, body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_administrator(ctx)
    require_fields(body, ("reason",))
    reason = require_text(body.get("reason"), "reason")
    db = dbmod.ensure_initialized()
    memberships = db.read("memberships", {"user_id": user_id, "site_team_id": ctx.site_team_id, "active": True}, limit=1)
    if not memberships:
        raise not_found("person")
    current_role = memberships[0].get("role")
    if current_role == "administrator":
        admins = [p for p in active_members(db, ctx.site_team_id) if p["role"] == "administrator"]
        if len(admins) <= 1:
            raise conflict("the last administrator is kept: make another administrator first")
    users = db.read("users", {"user_id": user_id}, limit=1)
    if not users:
        raise not_found("person")
    if not users[0].get("active"):
        raise conflict("that account is already closed")
    db.update("users", {"active": False, "closed_reason": reason}, {"user_id": user_id})
    db.update("memberships", {"active": False}, {"user_id": user_id, "site_team_id": ctx.site_team_id})
    try:
        auth_adapter.block(user_id)
    except Exception:
        pass
    sessmod.clear_user_sessions(db, user_id)
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "user.closed", resource_type="user", resource_id=user_id,
                            details={"reason": reason})
    return {"user_id": user_id, "closed": True}
