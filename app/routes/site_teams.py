"""Site teams: list the teams a person belongs to; the installation administrator opens a new team with its own administrator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from .. import clock
from .. import db as dbmod
from ..adapters import multi_tenant_rbac as rbac_adapter
from ..adapters import notification as notif_adapter
from ..adapters import user_auth as auth_adapter
from ..errors import conflict, forbidden, not_found, require_fields, require_text
from ..security import Context, get_context
from ..services import audit_service, records

router = APIRouter()


@router.post("/api/site-teams")
def create_site_team(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    if not ctx.is_installation_admin:
        raise forbidden("only the installation administrator can open a new site team")
    require_fields(body, ("name", "admin_email", "admin_name", "admin_password"))
    name = require_text(body.get("name"), "name")
    admin_email = require_text(body.get("admin_email"), "admin_email").lower()
    admin_name = require_text(body.get("admin_name"), "admin_name")
    admin_password = records.check_password(body.get("admin_password"), "admin_password")
    db = dbmod.ensure_initialized()
    existing = db.read("users", {"email": admin_email}, limit=1)
    if existing:
        raise conflict("email: an account already exists for this email")
    person = auth_adapter.register(admin_email, admin_password, admin_name, "administrator")
    admin_user_id = person["id"]
    now = clock.now_utc()
    team_id = db.insert("site_teams", {"name": name, "rbac_tenant": None, "created_at": now})
    db.update("site_teams", {"rbac_tenant": rbac_adapter.rbac_tenant(team_id)}, {"id": team_id})
    db.insert("users", {
        "user_id": admin_user_id, "email": admin_email, "name": admin_name,
        "role": "administrator", "active": True, "created_at": now,
    })
    db.insert("memberships", {
        "user_id": admin_user_id, "site_team_id": team_id, "role": "administrator",
        "active": True, "created_at": now,
    })
    # The installation administrator is made a member of every team they open, so switching works.
    db.insert("memberships", {
        "user_id": ctx.user_id, "site_team_id": team_id, "role": "administrator",
        "active": True, "created_at": now,
    })
    try:
        rbac_adapter.create_tenant(team_id, admin_user_id, name)
        rbac_adapter.add_member(team_id, ctx.user_id, "administrator", admin_user_id)
    except Exception:
        pass
    notif_adapter.ensure_default_email(team_id, admin_user_id, admin_email)
    notif_adapter.ensure_default_email(team_id, ctx.user_id, ctx.email)
    audit_service.log_event(team_id, ctx.user_id, "site_team.created", resource_type="site_team", resource_id=team_id,
                            details={"name": name, "admin_user_id": admin_user_id})
    return {"site_team_id": team_id, "admin_user_id": admin_user_id, "name": name}


@router.get("/api/site-teams")
def list_site_teams(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    memberships = db.read("memberships", {"user_id": ctx.user_id, "active": True}, order="id")
    out = []
    seen = set()
    for m in memberships:
        team_id = m["site_team_id"]
        if team_id in seen:
            continue
        seen.add(team_id)
        teams = db.read("site_teams", {"id": team_id}, limit=1)
        if not teams:
            continue
        out.append({"site_team_id": team_id, "name": teams[0].get("name"), "role": m.get("role")})
    out.sort(key=lambda t: (t.get("name") or "").lower())
    return {"site_teams": out, "count": len(out)}
