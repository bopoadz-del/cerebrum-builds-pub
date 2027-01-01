"""Adapter around multi_tenant_rbac: shops as tenants, members, and the product's permission map.

The shop manager also holds the counter and workshop permissions for operational acts (customers, bookings, deposits,
hand out, return, open repair, return to service, and writing, revising and cost-correcting damage charges - the
manager is then that charge's writer, so approving it stays refused to them even as sole manager), while price and
deposit change, damage approval, late-fee waiver, out_of_use and closing accounts stay manager-only (a sole manager may
still waive a late fee, recorded as one and the same person). A correction of a value is open to the shop manager and to
the role that entered that value. The creator-holds-every-permission-on-a-resource rule of the block is not used. The
last manager is kept, and another shop's record answers 404.
"""

from __future__ import annotations

import threading

from factory_stamped.store_blocks import load

from .errors import AppError, Conflict, Forbidden
from . import store

_block = load("multi_tenant_rbac")
Access = _block.Access
BlockRefused = _block.Refused
WHOLE_CUSTOMER = _block.WHOLE_CUSTOMER

COUNTER = "counter"
WORKSHOP = "workshop"
MANAGER = "manager"

COUNTER_PERMS = (
    "customers.read", "customers.write",
    "bookings.read", "bookings.write",
    "tools.read",
    "deposits.take", "handout.manage", "return.manage", "settlement.manage",
    "documents.issue", "reports.read", "chat.use",
)
WORKSHOP_PERMS = (
    "bookings.read", "tools.read",
    "damage.write", "damage.revise",
    "repairs.manage",
    "documents.read", "chat.use",
)
MANAGER_ONLY_PERMS = (
    "pricing.manage", "damage.approve", "latefee.waive", "repair.out_of_use",
    "staff.manage", "corrections.manage", "audit.read", "notifications.send", "notifications.read",
)
PRODUCT_PERMS = tuple(dict.fromkeys((*COUNTER_PERMS, *WORKSHOP_PERMS, *MANAGER_ONLY_PERMS)))

ROLE_PERMISSIONS = {
    COUNTER: tuple(sorted(COUNTER_PERMS)),
    WORKSHOP: tuple(sorted(WORKSHOP_PERMS)),
    MANAGER: tuple(sorted((*COUNTER_PERMS, *WORKSHOP_PERMS, *MANAGER_ONLY_PERMS))),
}

#: The block's own role words: a shop manager is the tenant's owner, so the last one is kept.
BLOCK_ROLE = {MANAGER: "owner", COUNTER: "counter", WORKSHOP: "workshop"}

_lock = threading.RLock()
_instance: dict = {}


def access() -> "Access":
    engine = store.get().engine
    with _lock:
        made = _instance.get("access")
        if made is not None and made.engine is engine:
            return made
        made = Access(engine)
        _instance["access"] = made
        return made


def reset() -> None:
    with _lock:
        _instance.clear()


def role_word(role: str) -> str:
    return BLOCK_ROLE.get(role, COUNTER)


def allowed(role: str, permission: str) -> bool:
    """The product's map: what a role may do."""
    if role not in ROLE_PERMISSIONS:
        return False
    return permission in ROLE_PERMISSIONS[role]


def check(role: str, permission: str) -> bool:
    return allowed(role, permission)


def open_shop(shop_id: str, owner_user_id: str, shop_name: str) -> None:
    """Open the tenant with the person who opened it as its first owner (shop manager)."""
    try:
        access().create_customer(
            shop_id, owner_user_id, name=shop_name,
            permissions=list(PRODUCT_PERMS),
            roles={
                COUNTER: list(ROLE_PERMISSIONS[COUNTER]),
                WORKSHOP: list(ROLE_PERMISSIONS[WORKSHOP]),
                MANAGER: list(ROLE_PERMISSIONS[MANAGER]),
            },
        )
    except BlockRefused as exc:
        raise Conflict(f"the shop could not be opened: {exc}") from None


def add_member(shop_id: str, user_id: str, role: str, asked_by: str) -> None:
    try:
        access().add_member(shop_id, user_id, role_word(role), asked_by=asked_by)
    except BlockRefused as exc:
        status = getattr(exc, "code", 400)
        raise AppError(str(exc), status=status if status in (400, 403, 404, 409) else 409) from None


def change_member(shop_id: str, user_id: str, role: str, asked_by: str) -> None:
    try:
        access().change_member(shop_id, user_id, role_word(role), asked_by=asked_by)
    except BlockRefused as exc:
        status = getattr(exc, "code", 400)
        raise AppError(str(exc), status=status if status in (400, 403, 404, 409) else 409) from None


def members(shop_id: str, asked_by: str) -> list[dict]:
    try:
        return access().members(shop_id, asked_by=asked_by)
    except BlockRefused as exc:
        raise Forbidden(str(exc)) from None


def block_check(shop_id: str, user_id: str, permission: str) -> bool:
    """The block's own answer for a member on the shop as a whole."""
    try:
        return bool(access().check(shop_id, user_id, permission, WHOLE_CUSTOMER))
    except BlockRefused:
        return False
    except TypeError:
        try:
            return bool(access().check(shop_id, user_id, permission))
        except BlockRefused:
            return False
