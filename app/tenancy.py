"""Adapter over the multi_tenant_rbac Store block.

Each hire shop is one tenant with its opening manager as owner; counter,
workshop and manager roles hold only what their role allows; every call is
checked in the signed-in shop and another shop's resource is not found.
"""

from __future__ import annotations

import threading

from factory_stamped.store_blocks import load

from app import config

ALL_PERMISSIONS = [
    "customers.manage",
    "customers.read",
    "bookings.manage",
    "hires.manage",
    "hires.read",
    "waivers.request",
    "damages.write",
    "conditions.write",
    "repairs.manage",
    "prices.manage",
    "approvals.decide",
    "staff.manage",
    "reports.read",
    "board.read",
    "chat.ask",
    "tools.read",
    "audit.read",
]

COUNTER_PERMISSIONS = [
    "customers.manage",
    "customers.read",
    "bookings.manage",
    "hires.manage",
    "hires.read",
    "waivers.request",
    "reports.read",
    "board.read",
    "chat.ask",
    "tools.read",
]

WORKSHOP_PERMISSIONS = [
    "damages.write",
    "conditions.write",
    "repairs.manage",
    "hires.read",
    "board.read",
    "chat.ask",
    "tools.read",
]

MANAGER_PERMISSIONS = list(ALL_PERMISSIONS)

ROLE_PERMISSIONS = {
    "manager": frozenset(MANAGER_PERMISSIONS),
    "counter": frozenset(COUNTER_PERMISSIONS),
    "workshop": frozenset(WORKSHOP_PERMISSIONS),
}

ROLES = ("counter", "workshop", "manager")

_LOCK = threading.Lock()
_ACCESS: dict[str, object] = {}


class TenancyRefused(Exception):
    def __init__(self, reason: str, code: int = 403) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code


def _module():
    return load("multi_tenant_rbac")


def _access():
    url = config.database_url()
    with _LOCK:
        found = _ACCESS.get(url)
        if found is None:
            mod = _module()
            found = mod.Access(url)
            _ACCESS[url] = found
        return found


def reset_cache() -> None:
    with _LOCK:
        _ACCESS.clear()


def _call(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - block refusal
        if exc.__class__.__name__ == "Refused":
            raise TenancyRefused(str(exc), code=getattr(exc, "code", 403) or 403) from exc
        raise


def role_allows(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role or "", frozenset())


def _block_role(role: str) -> str:
    """A shop manager holds every right in the tenant: the block's owner role."""
    return "owner" if role == "manager" else role


def create_shop(shop_id: str, owner_user_id: str, name: str) -> dict:
    return _call(
        lambda: _access().create_customer(
            shop_id,
            owner=owner_user_id,
            name=name,
            permissions=ALL_PERMISSIONS,
            roles={
                "counter": COUNTER_PERMISSIONS,
                "workshop": WORKSHOP_PERMISSIONS,
            },
        )
    )


def add_member(shop_id: str, user_id: str, role: str, asked_by: str) -> dict:
    return _call(lambda: _access().add_member(shop_id, user_id, _block_role(role), asked_by=asked_by))


def change_member(shop_id: str, user_id: str, role: str, asked_by: str) -> dict:
    return _call(lambda: _access().change_member(shop_id, user_id, _block_role(role), asked_by=asked_by))


def can(shop_id: str, user_id: str, permission: str) -> bool:
    try:
        return bool(_access().check(shop_id, user_id, permission))
    except Exception:  # noqa: BLE001
        return False


def may(role: str, shop_id: str, user_id: str, permission: str) -> bool:
    """The product's role right and the Store tenancy check both allow it."""
    if not role_allows(role, permission):
        return False
    return can(shop_id, user_id, permission)
