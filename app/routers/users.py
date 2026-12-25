from __future__ import annotations

from fastapi import APIRouter, Request

from app import config, schema
from app.errors import ApiError, read_payload, require_fields, validate_fixed, text_value
from app.roles import require_role, check_role_grant
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import auth_adapter, database_adapter as db, rbac_adapter

router = APIRouter()


def _public_user(row: dict):
    return {
        "id": row["id"], "email": row["email"], "name": row["name"], "role": row["role"],
        "tenant_id": row["tenant_id"], "owner_id": row.get("owner_id"),
        "contractor_id": row.get("contractor_id"), "blocked": bool(row.get("blocked")),
    }


def _cached_idem(tenant_id: str | None, scope: str, key: str | None):
    if not key:
        return None
    with db.connect() as conn:
        if tenant_id:
            return db.idempotency_get(conn, tenant_id, scope, key)
        row = db.first(conn.execute(schema.idempotency_keys.select().where(schema.idempotency_keys.c.scope == scope, schema.idempotency_keys.c.key == key)))
        if row:
            return db.json_loads(row["response_json"], None)
    return None


def _save_idem(tenant_id: str, scope: str, key: str | None, response: dict) -> None:
    if not key:
        return
    with db.transaction() as conn:
        existing = db.idempotency_get(conn, tenant_id, scope, key)
        if existing is None:
            db.idempotency_put(conn, tenant_id, scope, key, response)


@router.post("/users")
async def bootstrap_first_admin(request: Request):
    data = await read_payload(request)
    require_fields(data, ["email", "password", "name", "role", "idempotency_key"])
    validate_fixed(data, "role", ["office_manager"])
    key = text_value(data, "idempotency_key")
    cached = _cached_idem(None, "POST /users/bootstrap", key)
    if cached is not None:
        return cached
    with db.connect() as conn:
        profiles = db.rows(conn.execute(schema.user_profiles.select().limit(2)))
    if profiles:
        # Afterwards this route needs a signed-in office manager.
        actor = current_user(request)
        require_role(actor, "office_manager")
        tenant = actor["tenant_id"]
        cached = _cached_idem(tenant, "POST /users", key)
        if cached is not None:
            return cached
        if len(profiles) > 0:
            raise ApiError(409, "the first administrator already exists; create further people with POST /admin/users")
    email, password, name = config.first_admin_settings()
    missing = [n for n, v in (("FIRST_ADMIN_EMAIL", email), ("FIRST_ADMIN_PASSWORD", password), ("FIRST_ADMIN_NAME", name)) if not v]
    if missing:
        raise ApiError(503, f"{missing[0]} is not set; the first administrator is named only by FIRST_ADMIN_EMAIL, FIRST_ADMIN_PASSWORD and FIRST_ADMIN_NAME", field=missing[0])
    if email.lower() != (text_value(data, "email") or "").lower():
        raise ApiError(403, "bootstrap e-mail does not match FIRST_ADMIN_EMAIL", field="email")
    if password != str(data.get("password") or ""):
        raise ApiError(403, "bootstrap password does not match FIRST_ADMIN_PASSWORD", field="password")
    if name.strip() != (text_value(data, "name") or ""):
        raise ApiError(403, "bootstrap name does not match FIRST_ADMIN_NAME", field="name")
    # Create the first tenant, then the auth account and its product profile.
    tenant_id = db.new_id("ten")
    with db.transaction() as conn:
        existing = db.first(conn.execute(schema.tenants.select().limit(1)))
        if existing is None:
            conn.execute(schema.tenants.insert().values(id=tenant_id, name="Default Maintenance Company", created_at=db.now_iso(), created_by="bootstrap"))
        else:
            tenant_id = existing["id"]
    account = rbac_adapter.create_account(tenant_id, email, password, name, "office_manager", created_by="bootstrap")
    response = {
        "id": account["id"], "email": account["email"], "name": account["name"],
        "role": account["role"], "tenant_id": tenant_id,
        "message": "first office_manager administrator created from deploy settings",
    }
    _save_idem(tenant_id, "POST /users/bootstrap", key, response)
    log_event(tenant_id, account["id"], "tenant.create", "tenant", tenant_id, after={"name": "Default Maintenance Company"}, category="create")
    log_event(tenant_id, account["id"], "user.create", "user", account["id"], after=response, category="create")
    return response


@router.post("/tenants")
async def create_tenant(request: Request):
    actor = current_user(request)
    require_role(actor, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["tenant_name", "owner_email", "owner_password", "owner_name", "owner_role", "idempotency_key"])
    validate_fixed(data, "owner_role", ["office_manager"])
    key = text_value(data, "idempotency_key")
    cached = _cached_idem(actor["tenant_id"], "POST /tenants", key)
    if cached is not None:
        return cached
    tenant_name = text_value(data, "tenant_name")
    email = text_value(data, "owner_email").lower()
    with db.connect() as conn:
        if rbac_adapter.find_profile_by_email(conn, email):
            raise ApiError(422, "this e-mail is already registered", field="owner_email")
    tenant_id = db.new_id("ten")
    with db.transaction() as conn:
        rbac_adapter.create_tenant(conn, tenant_name, actor["id"]) if False else None
        conn.execute(schema.tenants.insert().values(id=tenant_id, name=tenant_name, created_at=db.now_iso(), created_by=actor["id"]))
    account = rbac_adapter.create_account(
        tenant_id, email, str(data.get("owner_password")), text_value(data, "owner_name"),
        "office_manager", created_by=actor["id"],
    )
    response = {
        "tenant_id": tenant_id, "owner_user_id": account["id"],
        "message": "second customer tenant created with its first office_manager",
    }
    _save_idem(actor["tenant_id"], "POST /tenants", key, response)
    log_event(tenant_id, account["id"], "tenant.create", "tenant", tenant_id, after={"name": tenant_name, "created_by": actor["id"]}, category="create")
    return response


@router.get("/tenants")
def list_tenants(request: Request):
    actor = current_user(request)
    with db.connect() as conn:
        rows = rbac_adapter.list_tenants(conn, actor["tenant_id"])
    tenants = [{"id": r["id"], "name": r["name"], "created_at": r["created_at"]} for r in rows]
    return {"tenants": tenants, "count": len(tenants), "message": "tenants visible to the signed-in caller"}


@router.post("/admin/users")
async def admin_create_user(request: Request):
    actor = current_user(request)
    require_role(actor, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["email", "password", "name", "role", "idempotency_key"])
    validate_fixed(data, "role", ["office_manager", "technician", "reporting_manager"])
    role = text_value(data, "role")
    check_role_grant(actor, role)
    key = text_value(data, "idempotency_key")
    cached = _cached_idem(actor["tenant_id"], "POST /admin/users", key)
    if cached is not None:
        return cached
    account = rbac_adapter.create_account(
        actor["tenant_id"], text_value(data, "email"), str(data.get("password")),
        text_value(data, "name"), role, created_by=actor["id"], actor=actor,
    )
    response = {
        "id": account["id"], "email": account["email"], "name": account["name"],
        "role": account["role"], "tenant_id": actor["tenant_id"], "message": "user created",
    }
    _save_idem(actor["tenant_id"], "POST /admin/users", key, response)
    log_event(actor["tenant_id"], actor["id"], "user.create", "user", account["id"], after=response, category="create")
    return response


@router.post("/owners/{owner_id}/users")
async def create_owner_user(owner_id: str, request: Request):
    actor = current_user(request)
    require_role(actor, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["email", "password", "name", "role", "idempotency_key"])
    validate_fixed(data, "role", ["owner"])
    key = text_value(data, "idempotency_key")
    cached = _cached_idem(actor["tenant_id"], "POST /owners/users", key)
    if cached is not None:
        return cached
    with db.connect() as conn:
        owner = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == actor["tenant_id"], schema.owners.c.id == owner_id)))
        if owner is None:
            raise ApiError(404, "owner not found")
        if not owner.get("active"):
            raise ApiError(409, "this owner is closed")
    account = rbac_adapter.create_account(
        actor["tenant_id"], text_value(data, "email"), str(data.get("password")),
        text_value(data, "name"), "owner", owner_id=owner_id, created_by=actor["id"],
    )
    response = {
        "id": account["id"], "email": account["email"], "name": account["name"],
        "role": "owner", "tenant_id": actor["tenant_id"], "owner_id": owner_id,
        "message": "owner sign-in created and bound to this owner company",
    }
    _save_idem(actor["tenant_id"], "POST /owners/users", key, response)
    log_event(actor["tenant_id"], actor["id"], "user.create", "user", account["id"], after=response, category="create")
    return response


@router.post("/contractors/{contractor_id}/users")
async def create_contractor_user(contractor_id: str, request: Request):
    actor = current_user(request)
    require_role(actor, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["email", "password", "name", "role", "idempotency_key"])
    validate_fixed(data, "role", ["contractor"])
    key = text_value(data, "idempotency_key")
    cached = _cached_idem(actor["tenant_id"], "POST /contractors/users", key)
    if cached is not None:
        return cached
    with db.connect() as conn:
        contractor = db.first(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == actor["tenant_id"], schema.contractors.c.id == contractor_id)))
        if contractor is None:
            raise ApiError(404, "contractor not found")
        if not contractor.get("active"):
            raise ApiError(409, "this contractor is closed")
    account = rbac_adapter.create_account(
        actor["tenant_id"], text_value(data, "email"), str(data.get("password")),
        text_value(data, "name"), "contractor", contractor_id=contractor_id, created_by=actor["id"],
    )
    response = {
        "id": account["id"], "email": account["email"], "name": account["name"],
        "role": "contractor", "tenant_id": actor["tenant_id"], "contractor_id": contractor_id,
        "message": "contractor sign-in created and bound to this contractor company",
    }
    _save_idem(actor["tenant_id"], "POST /contractors/users", key, response)
    log_event(actor["tenant_id"], actor["id"], "user.create", "user", account["id"], after=response, category="create")
    return response


@router.post("/users/{user_id}/close")
def close_user(user_id: str, request: Request):
    actor = current_user(request)
    require_role(actor, "office_manager")
    with db.connect() as conn:
        target = rbac_adapter.get_profile(conn, user_id, actor["tenant_id"])
    if target is None:
        raise ApiError(404, "user not found")
    if not target.get("blocked"):
        auth_adapter.block(user_id)
    with db.transaction() as conn:
        rbac_adapter.block_account(conn, user_id, actor["tenant_id"])
    response = {"user_id": user_id, "blocked": True, "message": "account closed; records created by this person are kept"}
    log_event(actor["tenant_id"], actor["id"], "user.close", "user", user_id, before={"blocked": bool(target.get("blocked"))}, after={"blocked": True}, category="account")
    return response


@router.get("/users")
def list_users(request: Request):
    actor = current_user(request)
    with db.connect() as conn:
        if actor["role"] in ("office_manager", "reporting_manager"):
            rows = rbac_adapter.list_profiles(conn, actor["tenant_id"])
        else:
            row = rbac_adapter.get_profile(conn, actor["id"], actor["tenant_id"])
            rows = [row] if row else []
    users = [_public_user(r) for r in rows]
    return {"users": users, "count": len(users), "message": "people visible to the signed-in caller"}
