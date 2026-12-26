"""Adapter to the multi_tenant_rbac block plus project role assignments and the same-person rule."""
from __future__ import annotations

import threading
import uuid
from typing import Any, Iterable, Optional

from factory_stamped.store_blocks import load

from .auth import Identity, person_public, require_customer
from .clock import now_iso, today_iso
from .config import get_settings
from .errors import AppError, forbidden, not_found, unprocessable
from .store import store

_mt = load("multi_tenant_rbac")
Access = _mt.Access
RbacRefused = _mt.Refused

PROJECT_ROLES = ["contractor", "supervising_engineer", "quality_manager", "client_representative", "admin"]
ALL_PROJECT_ROLES = ["admin", "contractor", "supervising_engineer", "quality_manager", "client_representative"]

PERMISSIONS = [
    "pour.read", "pour.plan", "pour.record", "inspection.request", "inspection.inspect",
    "ncr.raise", "ncr.disposition", "ncr.review", "ncr.approve", "ncr.repair", "ncr.verify",
    "striking.assess", "striking.approve", "exceedance.decide", "document.read", "document.upload",
    "evidence.upload", "diary.write", "assistant.ask", "register.read", "admin.manage",
]
ROLE_PERMISSIONS = {
    "contractor": ["pour.read", "pour.plan", "pour.record", "inspection.request", "ncr.disposition",
                   "ncr.repair", "striking.assess", "document.read", "evidence.upload", "diary.write",
                   "assistant.ask", "register.read"],
    "supervising_engineer": ["pour.read", "inspection.inspect", "ncr.raise", "ncr.verify", "striking.approve",
                             "striking.assess", "document.read", "document.upload", "evidence.upload",
                             "diary.write", "assistant.ask", "register.read"],
    "quality_manager": ["pour.read", "ncr.review", "document.read", "document.upload", "evidence.upload",
                        "assistant.ask", "register.read"],
    "client_representative": ["pour.read", "ncr.approve", "exceedance.decide", "document.read",
                              "evidence.upload", "assistant.ask", "register.read"],
    "admin": PERMISSIONS,
}

_lock = threading.Lock()
_access: Optional[Access] = None


def access() -> Access:
    global _access
    with _lock:
        if _access is None:
            st = store()
            if st.db is None:
                raise AppError(503, "database is not available")
            _access = Access(st.db.engine)
        return _access


def reset_rbac() -> None:
    global _access
    _access = None


def _block_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except RbacRefused as exc:
        # The product's own tables decide access in day-to-day routes; a block refusal here is kept as a refusal.
        raise AppError(int(getattr(exc, "code", 400) or 400), str(exc)) from exc


def membership(identity: Identity) -> Optional[dict[str, Any]]:
    if not identity.customer_id:
        return None
    rows = store().read("memberships", {"customer_id": identity.customer_id, "user_id": identity.user_id}, limit=1)
    return rows[0] if rows else None


def is_admin(identity: Identity) -> bool:
    if identity.is_admin:
        return True
    if not identity.customer_id:
        return False
    if store().count("project_roles", {"customer_id": identity.customer_id, "user_id": identity.user_id, "project_role": "admin"}) > 0:
        return True
    return False


def require_admin(identity: Identity) -> None:
    if not is_admin(identity):
        raise forbidden("an administrator role is needed")


def roles_on_project(identity: Identity, project_id: str) -> list[str]:
    if not identity.customer_id:
        return []
    rows = store().read("project_roles", {"customer_id": identity.customer_id, "project_id": project_id, "user_id": identity.user_id})
    return [r["project_role"] for r in rows]


def all_roles_in_customer(identity: Identity) -> list[str]:
    if not identity.customer_id:
        return []
    rows = store().read("project_roles", {"customer_id": identity.customer_id, "user_id": identity.user_id})
    roles = sorted({r["project_role"] for r in rows})
    if identity.is_admin and "admin" not in roles:
        roles.insert(0, "admin")
    return roles


def has_project_access(identity: Identity, project_id: str) -> bool:
    if not identity.customer_id:
        return False
    project = store().get("projects", project_id)
    if not project or project.get("customer_id") != identity.customer_id:
        return False
    if is_admin(identity):
        return True
    return bool(roles_on_project(identity, project_id))


def require_project(identity: Identity, project_id: str) -> dict[str, Any]:
    if not identity.customer_id:
        raise not_found("project")
    project = store().get("projects", project_id)
    if not project or project.get("customer_id") != identity.customer_id:
        raise not_found("project")
    return project


def require_project_access(identity: Identity, project_id: str) -> dict[str, Any]:
    project = require_project(identity, project_id)
    if not has_project_access(identity, project_id):
        raise forbidden("no role on this project")
    return project


def require_project_role(identity: Identity, project_id: str, allowed: Iterable[str]) -> str:
    """Return the matched role. Admin reaches every action; otherwise a project role is required."""
    allowed_list = list(allowed)
    require_project(identity, project_id)
    if is_admin(identity):
        return "admin"
    roles = roles_on_project(identity, project_id)
    for role in allowed_list:
        if role in roles:
            return role
    if not roles:
        raise forbidden("no role on this project")
    raise forbidden(f"this step needs one of: {', '.join(allowed_list)}")


def role_holders(customer_id: str, project_id: str, role: str, t: Any = None) -> list[dict[str, Any]]:
    reader = t if t is not None else store()
    rows = reader.read("project_roles", {"customer_id": customer_id, "project_id": project_id, "project_role": role})
    out = []
    for row in rows:
        m = reader.read("memberships", {"customer_id": customer_id, "user_id": row["user_id"]}, limit=1)
        if m and m[0].get("blocked"):
            continue
        out.append(row)
    return out


def other_role_holder_exists(customer_id: str, project_id: str, role: str, person_id: str, t: Any = None) -> bool:
    for row in role_holders(customer_id, project_id, role, t):
        if str(row["user_id"]) != str(person_id):
            return True
    return False


def same_person_decision(customer_id: str, project_id: str, role: str, actor_id: str, owner_id: Optional[str], t: Any = None) -> bool:
    """True when the actor is the only holder of the deciding role and is deciding their own record."""
    same = owner_id is not None and str(actor_id) == str(owner_id)
    if not same:
        return False
    if other_role_holder_exists(customer_id, project_id, role, actor_id, t):
        raise forbidden("nobody decides what is their own while somebody else in the customer may")
    return True


def _membership_id() -> str:
    return "mem_" + uuid.uuid4().hex


def create_organization(identity: Identity, organization_name: str, project_name: str, timezone: str,
                        confirm_email: str) -> dict[str, Any]:
    if not isinstance(confirm_email, str) or confirm_email.strip().lower() != identity.email.lower():
        raise unprocessable("confirm_email must equal the signed-in account email", "confirm_email")
    settings = get_settings()
    first_admin = bool(settings.first_admin_email and settings.first_admin_email == identity.email.lower())
    confirmed = identity.confirmed
    if not confirmed and first_admin:
        # FIRST_ADMIN_EMAIL is the operator's out-of-band confirmation of that one address.
        from .auth import mark_email_confirmed_for_deploy_named_admin
        confirmed = mark_email_confirmed_for_deploy_named_admin(identity.email)
    if not confirmed:
        raise forbidden("the account email is not confirmed yet: confirm it before setting up an organisation")
    if identity.customer_id or membership(identity):
        raise AppError(409, "this account already belongs to an organisation")
    customer_id = "cust_" + uuid.uuid4().hex[:16]
    project_id = "proj_" + uuid.uuid4().hex[:16]
    now = now_iso()
    st = store()
    try:
        _block_call(access().create_customer, customer_id, identity.user_id, name=organization_name,
                    permissions=PERMISSIONS, roles=ROLE_PERMISSIONS)
    except AppError:
        # The product's own tables still record the organisation if the optional block tables cannot be reached.
        pass
    member_id = _membership_id()
    try:
        with st.transaction() as t:
            t.insert("memberships", {"id": member_id, "customer_id": customer_id, "user_id": identity.user_id,
                                     "role": "admin" if first_admin else "member", "blocked": False, "created_at": now})
            t.insert("projects", {"id": project_id, "customer_id": customer_id, "name": project_name,
                                  "site_name": project_name, "timezone": timezone or settings.time_zone,
                                  "spec_reference": None, "authorised_exceedance_role": None,
                                  "authorised_exceedance_role_source": None, "authorised_exceedance_role_set_by": None,
                                  "created_by": identity.user_id, "created_at": now})
            if first_admin:
                for role in ALL_PROJECT_ROLES:
                    t.insert("project_roles", {"id": "pr_" + uuid.uuid4().hex, "customer_id": customer_id,
                                               "project_id": project_id, "user_id": identity.user_id,
                                               "project_role": role, "granted_by": identity.user_id, "created_at": now})
    except Exception:
        raise
    try:
        _block_call(access().create_resource, customer_id, project_id, name=project_name, asked_by=identity.user_id)
    except AppError:
        pass
    from .documents import seed_authority_documents
    try:
        seed_authority_documents(customer_id, project_id, identity.user_id)
    except Exception:
        pass
    return {"customer_id": customer_id, "project_id": project_id, "member_id": member_id,
            "roles": (["admin", *ALL_PROJECT_ROLES[1:]] if first_admin else ["member"]), "first_admin": first_admin}


def create_project(identity: Identity, name: str, site_name: str, timezone: str,
                   spec_reference: Optional[str], idempotency_key: Optional[str] = None) -> dict[str, Any]:
    require_admin(identity)
    customer_id = identity.customer_id
    project_id = "proj_" + uuid.uuid4().hex[:16]
    now = now_iso()
    settings = get_settings()
    st = store()
    def _do(t):
        t.insert("projects", {"id": project_id, "customer_id": customer_id, "name": name, "site_name": site_name,
                              "timezone": timezone or settings.time_zone, "spec_reference": spec_reference,
                              "authorised_exceedance_role": None, "authorised_exceedance_role_source": None,
                              "authorised_exceedance_role_set_by": None, "created_by": identity.user_id, "created_at": now})
        return {"project_id": project_id, "name": name, "site_name": site_name, "timezone": timezone or settings.time_zone,
                "spec_reference": spec_reference, "created_at": now}
    from .state import run_write
    result = run_write(customer_id, "projects.create", idempotency_key, _do)
    try:
        _block_call(access().create_resource, customer_id, result["project_id"], name=name, asked_by=identity.user_id)
    except AppError:
        pass
    from .documents import seed_authority_documents
    try:
        seed_authority_documents(customer_id, result["project_id"], identity.user_id)
    except Exception:
        pass
    return result


def list_members(customer_id: str) -> list[dict[str, Any]]:
    rows = store().read("memberships", {"customer_id": customer_id}, order="created_at")
    out = []
    for row in rows:
        p = person_public(row["user_id"]) or {}
        roles = store().read("project_roles", {"customer_id": customer_id, "user_id": row["user_id"]})
        out.append({
            "user_id": row["user_id"], "email": p.get("email"), "name": p.get("name"),
            "membership_role": row.get("role"), "blocked": bool(row.get("blocked")),
            "project_roles": [{"project_id": r["project_id"], "project_role": r["project_role"]} for r in roles],
        })
    return out


def grant_project_role(identity: Identity, user_id: str, project_id: str, project_role: str,
                       idempotency_key: Optional[str] = None) -> dict[str, Any]:
    require_admin(identity)
    if project_role not in PROJECT_ROLES:
        raise unprocessable(f"project_role must be one of: {', '.join(PROJECT_ROLES)}", "project_role")
    customer_id = identity.customer_id
    require_project(identity, project_id)
    person = person_public(user_id)
    if not person:
        raise not_found("person")
    st = store()
    now = now_iso()
    rows = st.read("memberships", {"customer_id": customer_id, "user_id": user_id}, limit=1)
    if not rows:
        st.insert("memberships", {"id": _membership_id(), "customer_id": customer_id, "user_id": user_id,
                                  "role": "member", "blocked": False, "created_at": now})
        try:
            _block_call(access().add_member, customer_id, user_id, "member", asked_by=identity.user_id)
        except AppError:
            pass
    existing = st.read("project_roles", {"customer_id": customer_id, "project_id": project_id,
                                         "user_id": user_id, "project_role": project_role}, limit=1)
    def _do(t):
        if existing:
            row = existing[0]
        else:
            row_id = "pr_" + uuid.uuid4().hex
            t.insert("project_roles", {"id": row_id, "customer_id": customer_id, "project_id": project_id,
                                       "user_id": user_id, "project_role": project_role,
                                       "granted_by": identity.user_id, "created_at": now})
            row = {"id": row_id}
        return {"assignment_id": row["id"], "user_id": user_id, "project_id": project_id,
                "project_role": project_role,
                "roles_granted": sorted(set(existing_project_roles(customer_id, project_id, user_id, t) + [project_role])),
                "same_person": str(identity.user_id) == str(user_id)}
    from .state import run_write
    result = run_write(customer_id, "members.role", idempotency_key, _do)
    try:
        _block_call(access().put_on, customer_id, project_id, user_id, project_role, asked_by=identity.user_id)
    except AppError:
        pass
    return result


def existing_project_roles(customer_id: str, project_id: str, user_id: str, t: Any = None) -> list[str]:
    reader = t if t is not None else store()
    rows = reader.read("project_roles", {"customer_id": customer_id, "project_id": project_id, "user_id": user_id})
    return [r["project_role"] for r in rows]


def close_member(identity: Identity, user_id: str) -> dict[str, Any]:
    require_admin(identity)
    if str(user_id) == str(identity.user_id):
        raise unprocessable("an administrator may not close their own account", "user_id")
    customer_id = identity.customer_id
    rows = store().read("memberships", {"customer_id": customer_id, "user_id": user_id}, limit=1)
    if not rows:
        raise not_found("member")
    from .auth import block_account
    try:
        block_account(user_id)
    except AppError:
        pass
    store().update("memberships", {"blocked": True}, {"id": rows[0]["id"]})
    tables = ["pours", "inspection_requests", "inspection_results", "temperature_readings", "striking_assessments",
              "cylinder_tests", "nonconformances", "diaries", "evidence_files", "documents", "formula_results"]
    preserved = 0
    for table in tables:
        try:
            preserved += store().count(table, {"customer_id": customer_id, "created_by": user_id})
        except Exception:
            pass
    return {"user_id": user_id, "blocked": True, "records_preserved": preserved}
