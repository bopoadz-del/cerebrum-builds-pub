"""Authentication routes: register, sign-in, refresh, logout, sessions, passwords, email confirmation and TOTP."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import ai, audit, auth
from ..auth import Identity, get_identity, read_json
from ..errors import require_fields, unprocessable
from ..rbac import ALL_PROJECT_ROLES, ROLE_PERMISSIONS, all_roles_in_customer, is_admin, roles_on_project
from ..store import store

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register")
async def register(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["email", "password", "name"])
    result = auth.register(data["email"], data["password"], data["name"], data.get("idempotency_key"))
    audit.record(None, result.get("user_id"), "auth.register", resource_type="user", resource_id=result.get("user_id"),
                 category="auth", details={"email": result.get("email")})
    return result


@router.post("/login")
async def login(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["email", "password"])
    result = auth.login(data["email"], data["password"], data.get("mfa_code"))
    audit.record(result.get("customer_id"), result.get("user_id"), "auth.login", resource_type="session",
                 category="auth", details={"email": result.get("email")})
    return result


@router.post("/refresh")
async def refresh(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["refresh_token"])
    return auth.refresh(data["refresh_token"])


@router.post("/logout")
async def logout(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    result = auth.logout(identity.access_token)
    audit.log(identity, "auth.logout", resource_type="session", category="auth")
    return result


@router.post("/forgot-password")
async def forgot_password(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["email"])
    result = auth.start_reset(data["email"])
    audit.record(None, None, "auth.forgot_password", resource_type="account", category="auth", details={"email": data["email"]})
    return result


@router.post("/reset-password")
async def reset_password(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["token", "new_password"])
    result = auth.finish_reset(data["token"], data["new_password"])
    audit.record(None, None, "auth.reset_password", resource_type="account", category="auth")
    return result


@router.post("/confirm-email/start")
async def confirm_email_start(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["email"])
    result = auth.start_confirm(data["email"])
    audit.record(None, None, "auth.confirm_email_start", resource_type="account", category="auth", details={"email": data["email"]})
    return result


@router.post("/confirm-email/confirm")
async def confirm_email_confirm(request: Request) -> dict[str, Any]:
    data = await read_json(request)
    require_fields(data, ["token"])
    result = auth.confirm_email(data["token"])
    audit.record(None, None, "auth.confirm_email", resource_type="account", category="auth", details={"email": result.get("email")})
    return result


@router.post("/totp/setup")
async def totp_setup(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    result = auth.totp_setup(identity)
    audit.log(identity, "auth.totp_setup", resource_type="user", resource_id=identity.user_id, category="auth")
    return result


@router.post("/totp/confirm")
async def totp_confirm(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["code"])
    result = auth.totp_confirm(identity, data["code"])
    audit.log(identity, "auth.totp_confirm", resource_type="user", resource_id=identity.user_id, category="auth")
    return result


@router.post("/totp/stop")
async def totp_stop(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["password"])
    result = auth.totp_stop(identity, data["password"], data.get("mfa_code"))
    audit.log(identity, "auth.totp_stop", resource_type="user", resource_id=identity.user_id, category="auth")
    return result


@router.post("/change-password")
async def change_password(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["old_password", "new_password"])
    result = auth.change_password(identity.access_token, data["old_password"], data["new_password"], identity.email)
    audit.log(identity, "auth.change_password", resource_type="user", resource_id=identity.user_id, category="auth",
              details={"sessions_ended": result.get("sessions_ended")})
    return result


@router.get("/session")
async def session(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    st = store()
    project_ids: list[str] = []
    roles: list[str] = all_roles_in_customer(identity)
    permissions: set[str] = set()
    if identity.customer_id:
        projects = st.read("projects", {"customer_id": identity.customer_id})
        if is_admin(identity):
            project_ids = [p["id"] for p in projects]
        else:
            role_rows = st.read("project_roles", {"customer_id": identity.customer_id, "user_id": identity.user_id})
            allowed = {r["project_id"] for r in role_rows}
            project_ids = [p["id"] for p in projects if p["id"] in allowed]
        if is_admin(identity):
            permissions = set(ROLE_PERMISSIONS["admin"])
        else:
            for role in roles:
                permissions.update(ROLE_PERMISSIONS.get(role, []))
    return {
        "user_id": identity.user_id, "email": identity.email, "name": identity.name,
        "customer_id": identity.customer_id, "project_ids": project_ids, "roles": roles,
        "permissions": sorted(permissions), "email_confirmed": identity.confirmed,
        "ai_connected": ai.ai_connected_flag(),
    }


@router.get("/sessions")
async def sessions(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rows = auth.sessions(identity.access_token)
    return {"sessions": rows, "count": len(rows)}
