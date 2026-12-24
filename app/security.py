"""Bearer-token authentication dependency and role/party guards.

Every route that is not declared open calls ``current_user``; a request with no
sign-in answers 401.  Tokens are signed with HANDY_SECRET_KEY from the deploy
environment; when it is missing, sign-in and token checks answer naming that
setting.
"""

from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from . import config, db
from .adapters import user_auth_adapter as auth_adapter
from .models import forbidden, unauthorized


def bearer_token(request) -> str:
    header = request.headers.get("authorization") or ""
    parts = header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise unauthorized("sign-in required: Authorization: Bearer <token>")
    return parts[1].strip()


def load_user_context(conn: sqlite3.Connection, user_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return None
    roles = [r["role"] for r in conn.execute(
        "SELECT role FROM user_roles WHERE user_id=? ORDER BY role", (user_id,)
    ).fetchall()]
    parties = conn.execute(
        "SELECT profile_id, role FROM parties WHERE user_id=? ORDER BY role", (user_id,)
    ).fetchall()
    parties = [{"profile_id": p["profile_id"], "role": p["role"]} for p in parties]
    by_role = {p["role"]: p["profile_id"] for p in parties}
    return {
        "user_id": row["user_id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "roles": roles,
        "parties": parties,
        "profiles": parties,
        "party_by_role": by_role,
        "created_at": row["created_at"],
    }


def current_user(request) -> dict:
    """Resolve the signed-in user from the bearer token (raises 401/503)."""
    token = bearer_token(request)
    secret = config.secret_key_or_error()  # raises ConfigError -> 503 naming HANDY_SECRET_KEY
    try:
        user_id = auth_adapter.verify_access_token(token, secret)
    except auth_adapter.TokenError as exc:
        raise unauthorized(f"invalid sign-in: {exc}")
    with db.transaction() as conn:
        user = load_user_context(conn, user_id)
    if not user:
        raise unauthorized("invalid sign-in: user no longer exists")
    return user


def has_role(user: dict, role: str) -> bool:
    return role in user.get("roles", [])


def require_role(user: dict, role: str) -> None:
    if not has_role(user, role):
        raise forbidden(f"requires the {role} role")


def party_id(user: dict, role: str) -> str | None:
    return user.get("party_by_role", {}).get(role)


def require_party(user: dict, role: str) -> str:
    profile_id = party_id(user, role)
    if not profile_id:
        raise forbidden(f"requires a {role} party profile ({role} role)")
    return profile_id
