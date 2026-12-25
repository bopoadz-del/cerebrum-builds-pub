"""Signed-in caller resolution.  Identity and tenant come only from the Bearer token."""
from __future__ import annotations

from typing import Any

from fastapi import Request

from app import schema
from app.errors import ApiError
from app.roles import require_role
from app.adapters import auth_adapter, database_adapter as db


def bearer_token(request: Request) -> str:
    raw = (request.headers.get("authorization") or "").strip()
    if not raw:
        raise ApiError(401, "sign in first: the Authorization header is missing")
    parts = raw.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "sign in first: use Authorization: Bearer <access_token>")
    return parts[1].strip()


def current_user(request: Request) -> dict[str, Any]:
    token = bearer_token(request)
    person = auth_adapter.who(token)
    user_id = person.get("id")
    with db.connect() as conn:
        row = db.first(
            conn.execute(
                schema.user_profiles.select().where(schema.user_profiles.c.id == user_id)
            )
        )
    if row is None:
        raise ApiError(401, "this sign-in has no product profile")
    if row.get("blocked"):
        raise ApiError(401, "this account is closed")
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
        "tenant_id": row["tenant_id"],
        "owner_id": row.get("owner_id"),
        "contractor_id": row.get("contractor_id"),
        "token": token,
        "session": person.get("session"),
    }


def require_auth(request: Request, *roles: str) -> dict[str, Any]:
    user = current_user(request)
    if roles:
        require_role(user, *roles)
    return user


def is_owner(user: dict[str, Any]) -> bool:
    return user.get("role") == "owner" and bool(user.get("owner_id"))


def is_contractor(user: dict[str, Any]) -> bool:
    return user.get("role") == "contractor" and bool(user.get("contractor_id"))


def is_technician(user: dict[str, Any]) -> bool:
    return user.get("role") == "technician"
