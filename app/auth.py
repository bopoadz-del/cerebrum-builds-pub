"""Signup, sign-in, current user, password change, profile correction and admin user management.

The first user created on an empty store may claim any roles including admin;
after that an unauthenticated signup asking for the admin role is refused with a
named reason and only an existing admin may create admin users through the admin
route.  Passwords are bcrypt hashes and the token signing key comes from
HANDY_SECRET_KEY in the deploy environment only.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request

from . import audit as audit_mod, config, db, security
from .adapters import user_auth_adapter as auth_adapter
from .models import (
    ROLES,
    forbidden,
    read_json_object,
    require_email,
    require_fields,
    require_password,
    require_roles,
    require_text,
    unauthorized,
    unprocessable,
    user_reply,
)

router = APIRouter()

ROLE_PREFIX = {"customer": "cus", "contractor": "con", "admin": "adm"}


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _create_user(conn, data: dict, actor: dict | None, *, allow_admin: bool) -> dict:
    require_fields(data, ["email", "password", "full_name", "roles"])
    email = require_email(data.get("email"))
    password = require_password(data.get("password"))
    full_name = require_text(data, "full_name", max_len=200)
    roles = require_roles(data.get("roles"))
    if "admin" in roles and not allow_admin:
        raise forbidden("roles: only an existing admin may create a user with the admin role "
                        "(the first user on an empty store may claim admin)")
    existing = conn.execute("SELECT user_id FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone()
    if existing:
        raise unprocessable("email", "is already registered")
    user_id = _new_id("usr")
    now = config.now_iso()
    plus = "+".join(roles)
    conn.execute(
        "INSERT INTO users(user_id, email, full_name, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, email, full_name, auth_adapter.hash_password(password), now),
    )
    profiles = []
    for role in roles:
        conn.execute("INSERT INTO user_roles(user_id, role) VALUES (?, ?)", (user_id, role))
        profile_id = _new_id(ROLE_PREFIX[role])
        conn.execute(
            "INSERT INTO parties(profile_id, user_id, role, created_at) VALUES (?, ?, ?, ?)",
            (profile_id, user_id, role, now),
        )
        profiles.append({"profile_id": profile_id, "role": role})
    user_row = conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    reply = user_reply(user_row, roles, profiles)
    audit_actor = actor or {"user_id": user_id, "email": email}
    audit_mod.append(conn, audit_actor, "user.created", "user", user_id, before=None,
                     after={"email": email, "full_name": full_name, "roles": roles, "profiles": profiles})
    return reply


@router.post("/v1/auth/signup")
async def signup(request: Request):
    data = await read_json_object(request)
    with db.transaction() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        allow_admin = count == 0
        reply = _create_user(conn, data, None, allow_admin=allow_admin)
    return reply


@router.post("/v1/auth/signin")
async def signin(request: Request):
    data = await read_json_object(request)
    require_fields(data, ["email", "password"])
    email_raw = data.get("email")
    password = data.get("password")
    if not isinstance(email_raw, str) or not email_raw.strip():
        raise unprocessable("email", "field is required")
    if not isinstance(password, str) or not password:
        raise unprocessable("password", "field is required")
    email = email_raw.strip().lower()
    secret = config.secret_key_or_error()  # 503 naming HANDY_SECRET_KEY when absent
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone()
        if not row or not auth_adapter.verify_password(password, row["password_hash"]):
            raise unauthorized("email or password is incorrect")
        user_id = row["user_id"]
        roles = [r["role"] for r in conn.execute(
            "SELECT role FROM user_roles WHERE user_id=? ORDER BY role", (user_id,)
        ).fetchall()]
        token = auth_adapter.issue_access_token(user_id, secret)
        audit_mod.append(conn, {"user_id": user_id, "email": row["email"]},
                         "user.signed_in", "user", user_id, before=None, after={"email": row["email"]})
    return {
        "access_token": token,
        "token_type": "Bearer",
        "user_id": user_id,
        "email": row["email"],
        "full_name": row["full_name"],
        "roles": roles,
    }


@router.get("/v1/auth/me")
def me(request: Request):
    user = security.current_user(request)
    return user_reply(user, user["roles"], user["profiles"])


@router.post("/v1/auth/change-password")
async def change_password(request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["current_password", "new_password"])
    current = data.get("current_password")
    new = require_password(data.get("new_password"), "new_password")
    if not isinstance(current, str) or not current:
        raise unprocessable("current_password", "field is required")
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id=?", (user["user_id"],)).fetchone()
        if not row or not auth_adapter.verify_password(current, row["password_hash"]):
            raise HTTPException(status_code=400, detail="current_password: is incorrect")
        conn.execute("UPDATE users SET password_hash=? WHERE user_id=?",
                     (auth_adapter.hash_password(new), user["user_id"]))
        audit_mod.append(conn, user, "user.password_changed", "user", user["user_id"],
                         before=None, after={"password": "changed"})
    return {"user_id": user["user_id"], "status": "changed"}


@router.patch("/v1/users/me")
async def update_me(request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["full_name"])
    full_name = require_text(data, "full_name", max_len=200)
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id=?", (user["user_id"],)).fetchone()
        conn.execute("UPDATE users SET full_name=? WHERE user_id=?", (full_name, user["user_id"]))
        audit_mod.append(conn, user, "user.updated", "user", user["user_id"],
                         before={"full_name": row["full_name"]}, after={"full_name": full_name})
    return {"user_id": user["user_id"], "email": user["email"], "full_name": full_name,
            "roles": user["roles"]}


@router.get("/v1/admin/users")
def admin_list_users(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    with db.transaction() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC, user_id ASC").fetchall()
        out = []
        for row in rows:
            roles = [r["role"] for r in conn.execute(
                "SELECT role FROM user_roles WHERE user_id=? ORDER BY role", (row["user_id"],)
            ).fetchall()]
            out.append({"user_id": row["user_id"], "email": row["email"],
                        "full_name": row["full_name"], "roles": roles})
    return out


@router.post("/v1/admin/users")
async def admin_create_user(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    data = await read_json_object(request)
    with db.transaction() as conn:
        reply = _create_user(conn, data, user, allow_admin=True)
    return reply
