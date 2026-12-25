"""Routes for setup state, the signed-in person's details, renter accounts and the business profile.

Renter accounts are created by the owner inside the owner's tenant; the renter role can never
be granted by a renter. Closing an account is a block hold that keeps every record. Email and
phone held here are the only addresses the product ever writes to.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from . import auth, config, db, rbac, scope, validation
from .errors import conflict, field_error, forbidden, not_found
from .scope import Viewer, require_owner

router = APIRouter()


def _contact_or_404(viewer: Viewer, user_id: str, role: str | None = None) -> dict[str, Any]:
    tdb = db.tenant_db(viewer.tenant_id)
    rows = tdb.read("customer_contacts", {"user_id": user_id})
    if not rows or (role and rows[0].get("role") != role):
        raise not_found("account not found")
    return rows[0]


@router.get("/auth/setup")
def auth_setup() -> dict[str, Any]:
    configured = bool(config.first_admin_email())
    exists = False
    if configured:
        exists = db.any_owner_exists()
    return {"registration_open": configured and not exists, "admin_configured": configured}


@router.get("/auth/me")
def auth_me(viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    contact = db.contact_by_user(viewer.user_id) or {}
    return {
        "user_id": viewer.user_id, "email": viewer.email,
        "name": contact.get("name") or viewer.name, "phone": contact.get("phone") or "",
        "address": contact.get("address") or "", "role": viewer.role,
        "customer_id": viewer.tenant_id,
    }


@router.patch("/auth/me")
def auth_me_patch(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    if "email" in body and body.get("email") is not None:
        given = str(body.get("email") or "").strip().lower()
        if given != viewer.email:
            raise field_error("email", "the email used for sign-in and notices changes only through the owner")
    validation.at_least_one(body, ["name", "phone", "address"], "give at least one of name, phone or address")
    updates: dict[str, Any] = {}
    for field in ("name", "phone", "address"):
        if validation.has(body, field):
            updates[field] = validation.need_str(body.get(field), field, max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    updates["updated_at"] = now_iso()
    tdb = db.tenant_db(viewer.tenant_id)
    contact = _contact_or_404(viewer, viewer.user_id)
    tdb.update_id("customer_contacts", contact["id"], updates)
    audit_log(viewer.tenant_id, viewer.user_id, "user.details_changed", resource_type="user", resource_id=viewer.user_id,
              details={k: v for k, v in updates.items() if k != "updated_at"})
    row = tdb.get("customer_contacts", contact["id"])
    return {"user_id": viewer.user_id, "name": row.get("name"), "phone": row.get("phone"), "address": row.get("address")}


@router.post("/renters")
def create_renter(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    validation.require_fields(body, ["email", "password", "name", "company_name", "phone", "address"])
    email = validation.need_str(body.get("email"), "email", max_len=254).lower()
    password = validation.validate_password(body.get("password"), "password")
    name = validation.need_str(body.get("name"), "name", max_len=255)
    company_name = validation.need_str(body.get("company_name"), "company_name", max_len=255)
    phone = validation.need_str(body.get("phone"), "phone", max_len=60)
    address = validation.need_str(body.get("address"), "address", max_len=500)
    try:
        person = auth.accounts().register(email, auth.block_password(password), name=name, role=rbac.RENTER_ROLE)
    except auth.Refused as exc:
        raise auth._map_refused(exc, field="password") from exc
    except Exception as exc:
        if isinstance(exc, auth.AccountsError):
            raise auth._map_accounts_error(exc) from exc
        raise
    rbac.add_renter(viewer.tenant_id, person["id"], asked_by=viewer.user_id)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    db.tenant_db(viewer.tenant_id).insert("customer_contacts", {
        "tenant_id": viewer.tenant_id, "user_id": person["id"], "email": email, "name": name,
        "company_name": company_name, "phone": phone, "address": address, "role": rbac.RENTER_ROLE,
        "created_at": now, "updated_at": now,
    })
    audit_log(viewer.tenant_id, viewer.user_id, "renter.created", resource_type="user", resource_id=person["id"],
              details={"email": email, "company_name": company_name})
    return {
        "id": person["id"], "email": email, "name": name, "role": rbac.RENTER_ROLE,
        "company_name": company_name, "phone": phone, "address": address,
    }


@router.get("/renters")
def list_renters(viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    rows = db.tenant_db(viewer.tenant_id).read("customer_contacts", {"role": rbac.RENTER_ROLE}, order="name")
    renters = [{
        "id": r["user_id"], "user_id": r["user_id"], "email": r["email"], "name": r["name"],
        "role": r["role"], "company_name": r.get("company_name") or "",
        "phone": r.get("phone") or "", "address": r.get("address") or "",
    } for r in rows]
    return {"renters": renters, "count": len(renters)}


@router.patch("/renters/{id}")
def patch_renter(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    contact = _contact_or_404(viewer, id, role=rbac.RENTER_ROLE)
    if "email" in body and body.get("email") is not None:
        given = str(body.get("email") or "").strip().lower()
        if given != contact.get("email"):
            raise field_error("email", "the email used for sign-in is not changed here")
    updates: dict[str, Any] = {}
    for field in ("name", "company_name", "phone", "address"):
        if validation.has(body, field):
            updates[field] = validation.need_str(body.get(field), field, max_len=500)
    if not updates:
        raise field_error("name", "give at least one of name, company_name, phone or address")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    updates["updated_at"] = now_iso()
    tdb = db.tenant_db(viewer.tenant_id)
    tdb.update_id("customer_contacts", contact["id"], updates)
    audit_log(viewer.tenant_id, viewer.user_id, "renter.details_changed", resource_type="user", resource_id=id,
              details={k: v for k, v in updates.items() if k != "updated_at"})
    row = tdb.get("customer_contacts", contact["id"])
    return {
        "id": id, "name": row.get("name"), "company_name": row.get("company_name"),
        "phone": row.get("phone"), "address": row.get("address"),
    }


@router.post("/auth/close-account")
def close_account(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    validation.require_fields(body, ["user_id"])
    target = validation.need_str(body.get("user_id"), "user_id", max_len=128)
    contact = _contact_or_404(viewer, target)
    if contact.get("role") == rbac.OWNER_ROLE:
        raise forbidden("the last owner cannot be closed")
    try:
        person = auth.accounts().block(target)
    except auth.Refused as exc:
        raise auth._map_refused(exc) from exc
    except auth.AccountsError as exc:
        raise auth._map_accounts_error(exc) from exc
    from .audit_adapter import log as audit_log

    audit_log(viewer.tenant_id, viewer.user_id, "account.closed", resource_type="user", resource_id=target,
              details={"email": contact.get("email"), "records_kept": True})
    return {"user_id": target, "blocked": bool(person.get("blocked"))}


@router.put("/business-profile")
def put_business_profile(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    validation.require_fields(body, ["company_name", "abn", "address", "email", "phone"])
    company_name = validation.need_str(body.get("company_name"), "company_name", max_len=255)
    abn = validation.need_str(body.get("abn"), "abn", max_len=32)
    address = validation.need_str(body.get("address"), "address", max_len=500)
    email = validation.need_str(body.get("email"), "email", max_len=254).lower()
    phone = validation.need_str(body.get("phone"), "phone", max_len=60)
    if "@" not in email:
        raise field_error("email", "must be an email address")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    tdb = db.tenant_db(viewer.tenant_id)
    existing = tdb.read("business_profiles", limit=1)
    values = {"company_name": company_name, "abn": abn, "address": address, "email": email, "phone": phone,
              "updated_by": viewer.user_id, "updated_at": now}
    if existing:
        tdb.update_id("business_profiles", existing[0]["id"], values)
    else:
        tdb.insert("business_profiles", {"tenant_id": viewer.tenant_id, **values})
    audit_log(viewer.tenant_id, viewer.user_id, "business_profile.set", resource_type="business_profile",
              resource_id=viewer.tenant_id, details=values)
    return {"company_name": company_name, "abn": abn, "address": address, "email": email, "phone": phone}
