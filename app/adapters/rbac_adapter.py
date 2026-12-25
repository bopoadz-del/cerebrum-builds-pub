"""Tenants, product roles and user profiles; tenants come only from the signed-in caller."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError

from app import config
from app.errors import ApiError
from app.roles import ROLES, check_role_grant
from app import schema
from app.adapters import database_adapter as db
from app.adapters import auth_adapter


def _profile_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
        "tenant_id": row["tenant_id"],
        "owner_id": row.get("owner_id"),
        "contractor_id": row.get("contractor_id"),
        "blocked": bool(row.get("blocked")),
        "created_at": row.get("created_at"),
    }


def get_profile(conn, user_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    where = [schema.user_profiles.c.id == user_id]
    if tenant_id is not None:
        where.append(schema.user_profiles.c.tenant_id == tenant_id)
    row = db.first(conn.execute(schema.user_profiles.select().where(*where)))
    return _profile_dict(row) if row else None


def find_profile_by_email(conn, email: str) -> dict[str, Any] | None:
    row = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.email == email.lower().strip())))
    if row is None:
        # older rows may preserve case
        row = db.first(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.email == email.strip())))
    return _profile_dict(row) if row else None


def list_profiles(conn, tenant_id: str) -> list[dict[str, Any]]:
    found = db.rows(
        conn.execute(
            schema.user_profiles.select()
            .where(schema.user_profiles.c.tenant_id == tenant_id)
            .order_by(schema.user_profiles.c.name, schema.user_profiles.c.email)
        )
    )
    return [_profile_dict(r) for r in found]


def create_tenant(conn, name: str, created_by: str | None = None) -> dict[str, Any]:
    tenant_id = f"ten_{uuid.uuid4().hex[:20]}"
    row = {"id": tenant_id, "name": name.strip(), "created_at": db.now_iso(), "created_by": created_by}
    conn.execute(schema.tenants.insert().values(**row))
    return row


def list_tenants(conn, tenant_id: str | None = None) -> list[dict[str, Any]]:
    stmt = schema.tenants.select().order_by(schema.tenants.c.created_at)
    if tenant_id is not None:
        stmt = stmt.where(schema.tenants.c.id == tenant_id)
    return db.rows(conn.execute(stmt))


def create_account(
    tenant_id: str,
    email: str,
    password: str,
    name: str,
    role: str,
    *,
    owner_id: str | None = None,
    contractor_id: str | None = None,
    created_by: str | None = None,
    password_field: str = "password",
    actor: dict[str, Any] | None = None,
) -> dict[str, Any]:
    email = email.strip().lower()
    name = name.strip()
    if role not in ROLES:
        raise ApiError(422, f"role must be one of: {', '.join(ROLES)}", field="role")
    if actor is not None:
        check_role_grant(actor, role)
    with db.connect() as conn:
        if find_profile_by_email(conn, email):
            raise ApiError(422, "this e-mail is already registered", field="email")
    person = auth_adapter.register(email, password, name, role, password_field=password_field)
    user_id = person["id"]
    try:
        with db.transaction() as conn:
            conn.execute(
                schema.user_profiles.insert().values(
                    id=user_id,
                    tenant_id=tenant_id,
                    email=email,
                    name=name,
                    role=role,
                    owner_id=owner_id,
                    contractor_id=contractor_id,
                    blocked=False,
                    created_at=db.now_iso(),
                    created_by=created_by,
                )
            )
    except IntegrityError as exc:
        try:
            auth_adapter.block(user_id)
        except Exception:  # noqa: BLE001
            pass
        raise ApiError(422, "this e-mail is already registered", field="email") from exc
    return {
        "id": user_id,
        "email": email,
        "name": name,
        "role": role,
        "tenant_id": tenant_id,
        **({"owner_id": owner_id} if owner_id is not None else {}),
        **({"contractor_id": contractor_id} if contractor_id is not None else {}),
    }


def block_account(conn, user_id: str, tenant_id: str) -> dict[str, Any]:
    row = get_profile(conn, user_id, tenant_id)
    if row is None:
        raise ApiError(404, "user not found")
    conn.execute(
        schema.user_profiles.update()
        .where(schema.user_profiles.c.id == user_id, schema.user_profiles.c.tenant_id == tenant_id)
        .values(blocked=True)
    )
    return row


def check(conn, tenant_id: str, user_id: str, permission: str | None = None) -> dict[str, Any]:
    profile = get_profile(conn, user_id, tenant_id)
    if profile is None:
        raise ApiError(404, "user not found")
    return {"allowed": True, "profile": profile, "permission": permission}
