"""Who is signed in, which site team they act in, and what their role may do.

Solo-actor rule: 'another inspector/supervisor/quality person exists' counts only active members of the
site team who actually hold that role. An administrator acting in a role is not a second holder. In a
one-person team the dual-control actions are therefore solo_actor and pass, with solo_actor true in the reply.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from fastapi import HTTPException, Request

from . import db as dbmod
from . import sessions as sessmod
from .adapters import user_auth as auth_adapter
from .errors import forbidden, unauthorized

ROLES = ("site_engineer", "site_supervisor", "inspector", "quality_engineer", "administrator")
DECIDING_ROLES = ("inspector", "quality_engineer", "administrator")


@dataclass
class Context:
    user_id: str
    email: str
    name: str
    role: str
    site_team_id: Any
    team_name: str
    token: str
    session_id: str = ""

    @property
    def is_administrator(self) -> bool:
        return self.role == "administrator"

    @property
    def is_installation_admin(self) -> bool:
        from . import config

        return bool(self.is_administrator and config.first_admin_email() and self.email.lower() == config.first_admin_email())


def _bearer(request: Request) -> str:
    header = request.headers.get("Authorization") or request.headers.get("authorization") or ""
    if not header.startswith("Bearer "):
        raise unauthorized("sign in is required")
    token = header[7:].strip()
    if not token:
        raise unauthorized("sign in is required")
    return token


def _active_memberships(db: Any, user_id: str) -> list[dict[str, Any]]:
    rows = db.read("memberships", {"user_id": user_id, "active": True}, order="id")
    return rows


def _user_row(db: Any, user_id: str) -> dict[str, Any] | None:
    rows = db.read("users", {"user_id": user_id}, limit=1)
    return rows[0] if rows else None


def get_context(request: Request) -> Context:
    token = _bearer(request)
    try:
        person = auth_adapter.who(token)
    except HTTPException as exc:
        raise unauthorized("sign in is required") from exc
    db = dbmod.ensure_initialized()
    user_id = person.get("id")
    if not user_id:
        raise unauthorized("sign in is required")
    user = _user_row(db, user_id)
    if user is None:
        raise unauthorized("sign in is required")
    if not user.get("active"):
        raise forbidden("this account is closed")

    sess = sessmod.find_session(db, token)
    if sess is None or sess.get("user_id") != user_id:
        memberships = _active_memberships(db, user_id)
        if not memberships:
            raise forbidden("you are not a member of any site team")
        sess = {"site_team_id": memberships[0]["site_team_id"]}
        sessmod.create_session(db, user_id, token, person.get("session", ""), memberships[0]["site_team_id"])

    team_id = sess.get("site_team_id")
    membership = db.read("memberships", {"user_id": user_id, "site_team_id": team_id, "active": True}, limit=1)
    if not membership:
        others = _active_memberships(db, user_id)
        if not others:
            raise forbidden("you are not a member of any site team")
        membership = others
        team_id = others[0]["site_team_id"]
        sessmod.set_team(db, token, team_id)

    team_rows = db.read("site_teams", {"id": team_id}, limit=1)
    if not team_rows:
        raise forbidden("that site team is not available")
    team = team_rows[0]
    role = membership[0].get("role") or user.get("role") or "site_engineer"
    return Context(
        user_id=user_id,
        email=user.get("email") or person.get("email") or "",
        name=user.get("name") or person.get("name") or "",
        role=role,
        site_team_id=team_id,
        team_name=team.get("name") or f"Site team {team_id}",
        token=token,
        session_id=person.get("session") or (sess.get("session_id") or ""),
    )


def role_allowed(ctx: Context, role: str) -> bool:
    """An administrator may act in any of the five roles."""
    return ctx.role == role or ctx.role == "administrator"


def require_roles(ctx: Context, *roles: str) -> None:
    if ctx.role == "administrator" or ctx.role in roles:
        return
    raise forbidden(f"this needs the role {roles[0] if roles else 'allowed'}")


def require_administrator(ctx: Context) -> None:
    if ctx.role != "administrator":
        raise forbidden("this needs the role administrator")


def _active_users(db: Any, team_id: Any) -> dict[str, dict[str, Any]]:
    members = db.read("memberships", {"site_team_id": team_id, "active": True})
    user_ids = [m["user_id"] for m in members]
    if not user_ids:
        return {}
    rows = db.read("users", {"user_id": {"in": user_ids}, "active": True})
    return {r["user_id"]: r for r in rows}


def active_members(db: Any, team_id: Any) -> list[dict[str, Any]]:
    """Active people of this site team with their product role."""
    members = db.read("memberships", {"site_team_id": team_id, "active": True}, order="id")
    users = _active_users(db, team_id)
    out = []
    for m in members:
        u = users.get(m["user_id"])
        if not u:
            continue
        out.append({
            "user_id": m["user_id"],
            "name": u.get("name") or "",
            "email": u.get("email") or "",
            "role": m.get("role") or "site_engineer",
            "site_team_id": team_id,
        })
    return out


def members_with_role(db: Any, team_id: Any, role: str) -> list[dict[str, Any]]:
    return [m for m in active_members(db, team_id) if m["role"] == role]


def other_role_holders(db: Any, team_id: Any, role: str, exclude_user_id: str) -> list[dict[str, Any]]:
    """Active members who actually hold this role, besides the actor. An administrator acting in a role is not counted."""
    return [m for m in members_with_role(db, team_id, role) if m["user_id"] != exclude_user_id]


def solo_actor_for(ctx: Context, db: Any, role: str) -> bool:
    """True when nobody else in the team actually holds this role (waives only the 'different person' rule, never the role)."""
    return len(other_role_holders(db, ctx.site_team_id, role, ctx.user_id)) == 0
