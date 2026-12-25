"""Viewer scoping inside a tenant.

The tenant always comes from the signed-in caller, never from a body. The owner sees all
tenant records; a renter sees only records tied to their own renter id, machines only when
named on one of their own contracts, and locations only for machines on their own accepted
(open) contract. Anything else answers 404, never 403 and never the record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import rbac
from .db import TenantDB
from .errors import forbidden, not_found


@dataclass
class Viewer:
    user_id: str
    tenant_id: str
    role: str
    email: str
    name: str = ""
    phone: str = ""
    address: str = ""
    company_name: str = ""
    session: str = ""
    token: str = ""

    @property
    def is_owner(self) -> bool:
        return self.role == rbac.OWNER_ROLE

    @property
    def is_renter(self) -> bool:
        return self.role == rbac.RENTER_ROLE


def require_owner(viewer: Viewer, permission: str = "fleet.manage") -> None:
    if not viewer.is_owner:
        raise forbidden("this action is only for the owner")
    rbac.require_permission(viewer.tenant_id, viewer.user_id, viewer.role, permission)


def require_any(viewer: Viewer, permission: str = "fleet.read") -> None:
    rbac.require_permission(viewer.tenant_id, viewer.user_id, viewer.role, permission)


def is_admin(viewer: Viewer) -> bool:
    return viewer.is_owner


def _machine_exists(tdb: TenantDB, machine_id: int) -> dict[str, Any]:
    machine = tdb.get("machines", machine_id)
    if not machine or machine.get("deleted"):
        raise not_found("machine not found")
    return machine


def renter_contract_machine_ids(tdb: TenantDB, viewer: Viewer, *, open_only: bool = False) -> set[int]:
    where: dict[str, Any] = {"renter_id": viewer.user_id}
    if open_only:
        where["status"] = "accepted"
    contracts = tdb.read("contracts", where)
    return {int(c["machine_id"]) for c in contracts}


def can_see_machine(tdb: TenantDB, viewer: Viewer, machine_id: int) -> bool:
    machine = tdb.get("machines", machine_id)
    if not machine or machine.get("deleted"):
        return False
    if viewer.is_owner:
        return True
    contracts = tdb.read("contracts", {"renter_id": viewer.user_id, "machine_id": machine_id}, limit=1)
    return bool(contracts)


def require_machine_view(tdb: TenantDB, viewer: Viewer, machine_id: int) -> dict[str, Any]:
    machine = _machine_exists(tdb, machine_id)
    if viewer.is_owner:
        return machine
    if not can_see_machine(tdb, viewer, machine_id):
        raise not_found("machine not found")
    return machine


def can_see_location(tdb: TenantDB, viewer: Viewer, machine_id: int) -> bool:
    machine = tdb.get("machines", machine_id)
    if not machine or machine.get("deleted"):
        return False
    if viewer.is_owner:
        return True
    contracts = tdb.read("contracts", {"renter_id": viewer.user_id, "machine_id": machine_id, "status": "accepted"}, limit=1)
    return bool(contracts)


def require_machine_for_location(tdb: TenantDB, viewer: Viewer, machine_id: int) -> dict[str, Any]:
    machine = _machine_exists(tdb, machine_id)
    if viewer.is_owner:
        return machine
    if not can_see_location(tdb, viewer, machine_id):
        raise not_found("machine not found")
    return machine


def require_booking_view(tdb: TenantDB, viewer: Viewer, booking_id: int) -> dict[str, Any]:
    booking = tdb.get("bookings", booking_id)
    if not booking:
        raise not_found("booking not found")
    if viewer.is_owner or booking["renter_id"] == viewer.user_id:
        return booking
    raise not_found("booking not found")


def require_contract_view(tdb: TenantDB, viewer: Viewer, contract_id: int) -> dict[str, Any]:
    contract = tdb.get("contracts", contract_id)
    if not contract:
        raise not_found("contract not found")
    if viewer.is_owner or contract["renter_id"] == viewer.user_id:
        return contract
    raise not_found("contract not found")


def require_invoice_view(tdb: TenantDB, viewer: Viewer, invoice_id: int) -> dict[str, Any]:
    invoice = tdb.get("invoices", invoice_id)
    if not invoice:
        raise not_found("invoice not found")
    if viewer.is_owner or invoice["renter_id"] == viewer.user_id:
        return invoice
    raise not_found("invoice not found")


def require_renter_contact(tdb: TenantDB, renter_id: str) -> dict[str, Any]:
    rows = tdb.read("customer_contacts", {"user_id": renter_id, "role": rbac.RENTER_ROLE}, limit=1)
    if not rows:
        raise not_found("renter not found")
    return rows[0]


def owner_contact(tdb: TenantDB) -> dict[str, Any] | None:
    rows = tdb.read("customer_contacts", {"role": rbac.OWNER_ROLE}, limit=1)
    return rows[0] if rows else None


def business_profile(tdb: TenantDB) -> dict[str, Any] | None:
    rows = tdb.read("business_profiles", limit=1)
    return rows[0] if rows else None
