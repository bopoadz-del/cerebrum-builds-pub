"""Shared hard rules, each checked in the same database transaction as the write that rests on it.

Machine availability, closing meter for check-in, date and meter for a maintenance service,
accepted contract before an invoice, payment not above the balance, unique references per
tenant, and the correction guards. A refused rule stores nothing and says how the record
stands now.

One open booking per machine is intended: a scheduled hold or an on-hire booking blocks a
second booking. The owner frees the machine by cancelling a scheduled hold before departure,
or by checking the machine in (status returned makes the machine available again, even
before the booking is closed).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .db import TenantDB
from .errors import conflict


def machine_state(machine: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": machine["id"], "fleet_ref": machine["fleet_ref"], "status": machine["status"],
        "machine_class": machine["machine_class"],
    }


def booking_state(booking: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": booking["id"], "machine_id": booking["machine_id"], "renter_id": booking["renter_id"],
        "status": booking["status"], "site_name": booking["site_name"],
        "expected_return_at": booking["expected_return_at"],
    }


def active_booking_for_machine(tdb: TenantDB, machine_id: int, *, exclude_id: int | None = None) -> dict[str, Any] | None:
    rows = tdb.read("bookings", {"machine_id": machine_id, "status": {"in": ["scheduled", "on_hire"]}}, order="-id")
    for row in rows:
        if exclude_id is not None and int(row["id"]) == exclude_id:
            continue
        return row
    return None


def check_machine_bookable(tdb: TenantDB, machine: dict[str, Any]) -> None:
    """A machine in maintenance or retired, or already booked out, cannot be booked out."""
    if machine.get("deleted"):
        raise conflict("this machine has been removed from the register", current_state=machine_state(machine))
    if machine["status"] == "retired":
        raise conflict("a retired machine cannot be booked out", current_state=machine_state(machine))
    if machine["status"] == "in_maintenance":
        raise conflict("a machine in maintenance cannot be booked out", current_state=machine_state(machine))
    active = active_booking_for_machine(tdb, machine["id"])
    if active is not None:
        raise conflict("this machine already has an open booking (scheduled or on hire); one open booking per machine is intended",
                       current_state=booking_state(active))


def check_machine_departable(tdb: TenantDB, machine: dict[str, Any], booking: dict[str, Any]) -> None:
    if machine.get("deleted"):
        raise conflict("this machine has been removed from the register", current_state=machine_state(machine))
    if machine["status"] == "in_maintenance":
        raise conflict("a machine in maintenance cannot be booked out", current_state=machine_state(machine))
    if machine["status"] == "retired":
        raise conflict("a retired machine cannot be booked out", current_state=machine_state(machine))
    other = active_booking_for_machine(tdb, machine["id"], exclude_id=int(booking["id"]))
    if other is not None:
        raise conflict("this machine already has another open booking", current_state=booking_state(other))


def contract_covering(tdb: TenantDB, machine_id: int, renter_id: str, departure_date: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(accepted contract, proposed contract) covering the departure date for this machine and renter."""
    base = {"machine_id": machine_id, "renter_id": renter_id, "hire_start": {"<=": departure_date}, "hire_end": {">=": departure_date}}
    accepted = tdb.read("contracts", {**base, "status": "accepted"}, order="-accepted_at", limit=1)
    if accepted:
        return accepted[0], None
    proposed = tdb.read("contracts", {**base, "status": "proposed"}, order="-id", limit=1)
    return None, (proposed[0] if proposed else None)


def check_invoice_total_above_paid(tdb: TenantDB, invoice_id: int, total: Decimal, balance_fn) -> None:
    """A correction cannot push a paid invoice below what is still paid (net payments)."""
    net_paid = balance_fn(tdb, invoice_id)["net_paid"]
    if total < net_paid:
        raise conflict(
            f"the corrected invoice total {total} would be below the net payments already recorded ({net_paid})",
            current_state={"invoice_id": invoice_id, "net_paid": str(net_paid), "new_total": str(total)},
        )
