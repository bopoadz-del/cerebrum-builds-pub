"""The multi_tenant_rbac block: site teams, members, roles and checks, with the signed-in person id beside the input."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import HTTPException

from factory_stamped.store_blocks import load
from .. import db as dbmod

_mod = load("multi_tenant_rbac")
Access = _mod.Access
Refused = _mod.Refused

PERMISSIONS = (
    "dashboard.read", "pours.manage", "inspections.raise", "inspections.answer",
    "temperatures.record", "cylinders.manage", "formwork.clear", "formwork.remove",
    "non_conformances.raise", "non_conformances.manage", "non_conformances.close",
    "evidence.upload", "evidence.withdraw", "exports.run", "assistant.ask",
    "audit.read", "users.manage",
)

ROLE_PERMISSIONS = {
    "site_engineer": ["dashboard.read", "pours.manage", "inspections.raise", "temperatures.record",
                      "cylinders.manage", "formwork.clear", "non_conformances.raise",
                      "evidence.upload", "exports.run", "assistant.ask"],
    "site_supervisor": ["dashboard.read", "pours.manage", "temperatures.record", "formwork.remove",
                        "non_conformances.raise", "evidence.upload", "exports.run", "assistant.ask"],
    "inspector": ["dashboard.read", "inspections.answer", "non_conformances.raise",
                  "evidence.upload", "exports.run", "assistant.ask"],
    "quality_engineer": ["dashboard.read", "inspections.answer", "temperatures.record", "cylinders.manage",
                         "formwork.clear", "non_conformances.raise", "non_conformances.manage",
                         "non_conformances.close", "evidence.upload", "evidence.withdraw",
                         "exports.run", "assistant.ask", "audit.read"],
    "administrator": list(PERMISSIONS),
}

_lock = threading.Lock()
_access: dict[str, Any] = {}


def access() -> Any:
    url = dbmod.config.database_url() if hasattr(dbmod, "config") else None
    from .. import config
    url = config.database_url()
    with _lock:
        found = _access.get(url)
        if found is None:
            found = Access(dbmod.get_db().engine)
            _access[url] = found
        return found


def reset() -> None:
    with _lock:
        _access.clear()


def rbac_tenant(site_team_id: Any) -> str:
    return f"site_team_{site_team_id}"


def _as_http(exc: Refused) -> HTTPException:
    return HTTPException(status_code=getattr(exc, "code", 400) or 400, detail=str(exc))


def create_tenant(site_team_id: Any, owner_id: str, name: str) -> dict[str, Any]:
    tenant = rbac_tenant(site_team_id)
    try:
        return access().create_customer(tenant, owner_id, name, permissions=PERMISSIONS, roles=ROLE_PERMISSIONS)
    except Refused as exc:
        raise _as_http(exc) from exc


def add_member(site_team_id: Any, person_id: str, role: str, asked_by: str) -> dict[str, Any]:
    try:
        return access().add_member(rbac_tenant(site_team_id), person_id, role, asked_by=asked_by)
    except Refused as exc:
        raise _as_http(exc) from exc


def change_member(site_team_id: Any, person_id: str, role: str, asked_by: str) -> dict[str, Any]:
    try:
        return access().change_member(rbac_tenant(site_team_id), person_id, role, asked_by=asked_by)
    except Refused as exc:
        raise _as_http(exc) from exc


def check(site_team_id: Any, person_id: str, permission: str) -> bool:
    try:
        return bool(access().check(rbac_tenant(site_team_id), person_id, permission))
    except Exception:
        return False


def list_tenants(person_id: str) -> list[dict[str, str]]:
    try:
        return access().customers_of(person_id)
    except Exception:
        return []
