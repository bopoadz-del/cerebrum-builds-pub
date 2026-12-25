"""Adapter over multi_tenant_rbac: the owner tenant, renter memberships and permission checks."""

from __future__ import annotations

import threading
import uuid
from typing import Any

from factory_stamped import store_blocks

from . import config
from .errors import ProductError, forbidden


def _rbac_module():
    return store_blocks.load("multi_tenant_rbac")


_rbac = _rbac_module()
Access = _rbac.Access

OWNER_ROLE = "owner"
RENTER_ROLE = "renter"

PERMISSIONS = [
    "fleet.manage", "fleet.read", "locations.manage", "locations.read",
    "maintenance.manage", "rates.manage", "contracts.manage", "contracts.respond",
    "bookings.manage", "bookings.read", "invoices.manage", "invoices.read",
    "payments.manage", "disputes.raise", "disputes.decide", "chat.ask",
    "notifications.read",
]
RENTER_PERMISSIONS = [
    "fleet.read", "contracts.respond", "bookings.read", "invoices.read",
    "locations.read", "disputes.raise", "chat.ask", "notifications.read",
]

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {"url": None, "access": None}


def _access() -> Access:
    url = config.database_url()
    with _LOCK:
        if _STATE["access"] is None or _STATE["url"] != url:
            _STATE["access"] = _rbac_module().Access(url)
            _STATE["url"] = url
        return _STATE["access"]


def new_tenant_id() -> str:
    return "fleet_" + uuid.uuid4().hex[:16]


def create_tenant(tenant_id: str, owner_id: str, name: str) -> dict[str, Any]:
    try:
        return _access().create_customer(
            tenant_id, owner_id, name=name or tenant_id,
            permissions=PERMISSIONS, roles={RENTER_ROLE: RENTER_PERMISSIONS},
        )
    except Exception as exc:
        raise ProductError(409, f"the tenant could not be created: {exc}") from exc


def add_renter(tenant_id: str, user_id: str, asked_by: str) -> dict[str, Any]:
    try:
        return _access().add_member(tenant_id, user_id, RENTER_ROLE, asked_by=asked_by)
    except Exception as exc:
        raise ProductError(403, f"the renter membership could not be added: {exc}") from exc


def can(tenant_id: str, user_id: str, permission: str) -> bool:
    try:
        decision = _access().check(tenant_id, user_id, permission)
        return bool(decision)
    except Exception:
        return False


def require_permission(tenant_id: str, user_id: str, role: str, permission: str) -> None:
    if role == OWNER_ROLE:
        # the owner role holds every permission of the tenant; still ask the block
        if not can(tenant_id, user_id, permission):
            raise forbidden(f"the owner does not hold {permission} in this tenant")
        return
    if not can(tenant_id, user_id, permission):
        raise forbidden(f"your role may not do {permission}")


def members(tenant_id: str, asked_by: str) -> list[dict[str, Any]]:
    try:
        return _access().members(tenant_id, asked_by=asked_by)
    except Exception:
        return []
