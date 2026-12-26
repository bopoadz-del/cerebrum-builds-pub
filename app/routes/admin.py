"""Administrator routes: onboarding, members and roles, account closure, limits and defect table."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request

from .. import audit, auth, rbac
from ..auth import get_identity, read_json
from ..calculations import limits
from ..calculations.exact import num
from ..clock import now_iso, today_iso
from ..config import get_settings
from ..errors import require_fields, require_fixed, unprocessable
from ..state import run_write
from ..store import store

router = APIRouter()


@router.post("/api/onboarding/organization")
async def onboarding(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["organization_name", "project_name", "timezone", "confirm_email"])
    key = data.get("idempotency_key")
    if key:
        from ..state import idempotent_get
        existing = idempotent_get(store(), identity.customer_id or "", "onboarding.organization", key)
        if existing is not None:
            return existing
    result = rbac.create_organization(identity, data["organization_name"], data["project_name"],
                                     data["timezone"], data["confirm_email"])
    if key:
        try:
            from ..state import idempotent_put
            with store().transaction() as t:
                idempotent_put(t, result["customer_id"], "onboarding.organization", key, result)
        except Exception:
            pass
    audit.record(result["customer_id"], identity.user_id, "organization.created", resource_type="customer",
                 resource_id=result["customer_id"], project_id=result["project_id"], category="admin",
                 details={"first_admin": result.get("first_admin")})
    return result


@router.get("/api/admin/members")
async def list_members(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    members = rbac.list_members(identity.customer_id)
    return {"members": members, "count": len(members)}


@router.post("/api/admin/members/role")
async def grant_role(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["user_id", "project_id", "project_role"])
    require_fixed(data, "project_role", rbac.PROJECT_ROLES)
    rbac.require_admin(identity)
    result = rbac.grant_project_role(identity, data["user_id"], data["project_id"], data["project_role"],
                                     data.get("idempotency_key"))
    audit.log(identity, "member.role_granted", resource_type="user", resource_id=data["user_id"],
              project_id=data["project_id"], category="admin", details={"project_role": data["project_role"]})
    return result


@router.post("/api/admin/members/{user_id}/close")
async def close_member(user_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    result = rbac.close_member(identity, user_id)
    audit.log(identity, "member.closed", resource_type="user", resource_id=user_id, category="admin",
              details={"records_preserved": result.get("records_preserved")})
    return result


@router.post("/api/admin/members/{user_id}/clear-totp")
async def clear_member_totp(user_id: str, request: Request) -> dict[str, Any]:
    """Open point: an administrator clears a member's lost/changed authenticator secret so they enrol again."""
    identity = get_identity(request)
    rbac.require_admin(identity)
    member = store().read("memberships", {"customer_id": identity.customer_id, "user_id": user_id}, limit=1)
    if not member:
        from ..errors import not_found
        raise not_found("member")
    result = auth.clear_totp_for(user_id)
    audit.log(identity, "member.totp_cleared", resource_type="user", resource_id=user_id, category="admin")
    return {"user_id": user_id, **result}


@router.get("/api/admin/settings/limits")
async def get_limits(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    st = store()
    resolved = limits.resolve_settings(identity.customer_id)
    settings_out: dict[str, Any] = {}
    for key in limits.SETTING_KEYS:
        item = resolved[key]
        settings_out[key] = {
            "key": key, "value": num(item["value"]), "source": item["source"], "version": item.get("version", 0),
            "effective_from": item.get("effective_from"), "changed_by": item.get("changed_by"),
            "from": item.get("from"),
            "project_override": None,
        }
    rows = st.read("limit_settings", {"customer_id": identity.customer_id}, order=["key", "version"])
    versions = [{
        "setting_id": r["id"], "key": r["key"], "value": num(limits.decimal(r["value"], r["key"])),
        "source": r["source"], "version": r["version"], "effective_from": r.get("effective_from"),
        "changed_by": r.get("changed_by"), "created_at": r.get("created_at"),
    } for r in rows]
    return {"settings": settings_out, "versions": versions, "current_timezone": get_settings().time_zone}


@router.put("/api/admin/settings/limits")
async def put_limits(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    data = await read_json(request)
    require_fields(data, ["key", "value", "source"])
    key, value, source = limits.validate_setting(data.get("key"), data.get("value"), data.get("source"))
    effective_from = limits._date_text(data.get("effective_from"))
    customer_id = identity.customer_id
    st = store()

    def _do(t: Any) -> dict[str, Any]:
        existing = t.read("limit_settings", {"customer_id": customer_id, "key": key})
        version = max([int(r.get("version") or 0) for r in existing] + [0]) + 1
        sid = "lim_" + uuid.uuid4().hex
        now = now_iso()
        t.insert("limit_settings", {
            "id": sid, "customer_id": customer_id, "key": key, "value": str(value), "source": source,
            "version": version, "effective_from": effective_from, "changed_by": identity.user_id, "created_at": now,
        })
        return {"setting_id": sid, "key": key, "value": num(value), "version": version, "source": source,
                "effective_from": effective_from, "changed_by": identity.user_id}
    result = run_write(customer_id, "admin.settings.limits", data.get("idempotency_key"), _do)
    audit.log(identity, "limit.setting_changed", resource_type="limit_setting", resource_id=result["setting_id"],
              category="admin", details={"key": key, "value": str(value), "version": result["version"], "source": source})
    return result


@router.post("/api/admin/settings/defect-table")
async def post_defect_table(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    data = await read_json(request)
    require_fields(data, ["defect_name", "severity", "action", "source"])
    require_fixed(data, "severity", ["Critical", "Major", "Minor"])
    defect_name, severity, action, source = limits.validate_defect_change(
        data["defect_name"], data["severity"], data["action"], data["source"])
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        existing = [r for r in t.read("defect_table", {"customer_id": customer_id})
                    if str(r.get("defect_name") or "").strip().lower() == defect_name.lower()]
        version = max([int(r.get("version") or 0) for r in existing] + [0]) + 1
        eid = "def_" + uuid.uuid4().hex
        t.insert("defect_table", {
            "id": eid, "customer_id": customer_id, "defect_name": defect_name, "severity": severity,
            "action": action, "source": source, "version": version, "changed_by": identity.user_id,
            "created_at": now_iso(),
        })
        return {"entry_id": eid, "defect_name": defect_name, "severity": severity, "action": action,
                "version": version, "source": source}
    result = run_write(customer_id, "admin.settings.defect_table", data.get("idempotency_key"), _do)
    audit.log(identity, "defect_table.entry_added", resource_type="defect_table", resource_id=result["entry_id"],
              category="admin", details={"defect_name": defect_name, "severity": severity, "version": result["version"]})
    return result
