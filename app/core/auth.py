"""FastAPI dependency that resolves the signed-in person and customer from the Bearer token."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header

from app.core.errors import forbidden, unauthorized
from app.integrations import rbac_adapter, user_auth_adapter


@dataclass(frozen=True)
class Principal:
    user_id: str
    customer_id: str
    email: str
    name: str
    role: str
    session: str
    access_token: str


def _bearer(authorization: str | None) -> str:
    if not authorization or not isinstance(authorization, str):
        raise unauthorized("Sign in is required")
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise unauthorized("Sign in is required")
    return parts[1].strip()


def get_principal(authorization: str | None = Header(default=None, alias="Authorization")) -> Principal:
    token = _bearer(authorization)
    found = user_auth_adapter.who(token)
    return Principal(
        user_id=found["id"],
        customer_id=found["customer_id"],
        email=found.get("email") or "",
        name=found.get("name") or "",
        role=found.get("role") or "",
        session=found.get("session") or "",
        access_token=token,
    )


def require_permission(principal: Principal, permission: str) -> None:
    rbac_adapter.require_permission(principal.customer_id, principal.user_id, permission)


def require_owner(principal: Principal) -> None:
    if principal.role != "owner":
        raise forbidden("This action needs the customer's administrator")
    require_permission(principal, "user.manage")


def is_installation_admin(principal: Principal) -> bool:
    from app.config import settings

    expected = settings.platform_admin_email()
    return bool(expected) and principal.email.lower() == expected and principal.role == "owner"
