"""Correction routes: a value typed wrong is put right at every stage, with a reason.

The owner is the named role that corrects locked records. The old value and its history are
kept in record_versions and corrections; re-entering the same value is refused; totals that
rest on the corrected value are recalculated. A corrected contract term on an accepted
contract bumps the version, returns it to proposed for a new renter acceptance, and names the
invoices already raised (they stay as raised until the owner corrects or credits each one;
a corrected booking names the invoice raised from it the same way). A cancelled invoice
takes no correction and an invoice correction that would push total below net payments is
refused.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, formula, invoices, maintenance, money, notifications, rates, scope, timeutil, validation, workflows
from .errors import conflict, field_error, not_found
from .money import D, num, q2
from .payments import invoice_balance_summary, invoice_state
from .scope import Viewer, require_owner
from .timeutil import now_iso, parse_date

router = APIRouter()

MACHINE_FIELDS = ("fleet_ref", "machine_class", "size_tonnes", "hour_meter", "home_yard")
LOCATION_FIELDS = ("location_type", "site_name", "note")
SERVICE_FIELDS = ("service_date", "meter_reading", "note")
BOOKING_FIELDS = ("checkout_hour_meter", "checkin_hour_meter", "checked_out_at", "checked_in_at",
                  "site_name", "damage_note", "expected_return_at")
CONTRACT_FIELDS = ("rate_basis", "hire_start", "hire_end", "site_name", "terms")
INVOICE_FIELDS = ("invoice_number", "issue_date", "line_quantity", "line_unit_rate", "line_description")
PAYMENT_FIELDS = ("payment_date", "amount", "method", "reference")


def _same(old: Any, new: Any) -> bool:
    if old is None and new is None:
        return True
    if isinstance(old, Decimal) or isinstance(new, Decimal):
        try:
            return D(old) == D(new)
        except Exception:
            return False
    return str(old) == str(new)


def _shown(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _base_body(body: dict[str, Any], allowed: tuple[str, ...]) -> tuple[str, str, Any]:
    validation.require_fields(body, ["field_name", "new_value", "reason"])
    field_name = validation.fixed_set(body.get("field_name"), "field_name", allowed)
    reason = validation.need_str(body.get("reason"), "reason", max_len=1000)
    return field_name, reason, body.get("new_value")


# ------------------------------------------------------------------ machines

def _parse_machine_value(field_name: str, value: Any) -> Any:
    if field_name == "fleet_ref":
        return validation.need_str(value, "new_value", max_len=60)
    if field_name == "machine_class":
        from .fleet import MACHINE_CLASSES
        return validation.fixed_set(value, "new_value", MACHINE_CLASSES)
    if field_name == "size_tonnes":
        return validation.need_decimal(value, "new_value", places=2, positive=True)
    if field_name == "hour_meter":
        return validation.need_hours(value, "new_value")
    if field_name == "home_yard":
        return validation.need_str(value, "new_value", max_len=200)
    raise field_error("field_name", "not a correctable machine field")


@router.post("/machines/{id}/corrections")
def correct_machine(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    machine_id = validation.parse_id(id, "id")
    field_name, reason, raw_new = _base_body(body, MACHINE_FIELDS)
    new_value = _parse_machine_value(field_name, raw_new)
    from .audit_adapter import log as audit_log
    from .fleet import check_size

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        machine = tdb.get("machines", machine_id)
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        old_value = machine.get(field_name)
        if _same(old_value, new_value):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        if field_name == "fleet_ref":
            for other in tdb.read("machines", {"fleet_ref": new_value}):
                if int(other["id"]) != machine_id:
                    raise field_error("new_value", "fleet_ref is already used by another machine")
        if field_name in ("machine_class", "size_tonnes"):
            cls = new_value if field_name == "machine_class" else machine["machine_class"]
            size = new_value if field_name == "size_tonnes" else D(machine["size_tonnes"])
            check_size(cls, D(size))
        tdb.update_id("machines", machine_id, {field_name: new_value, "updated_at": now})
        updated = tdb.get("machines", machine_id)
        version = tdb.add_version("machine", machine_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: _shown(old_value)}, new_value={field_name: _shown(new_value)},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("machine", machine_id, field_name, _shown(old_value),
                                           _shown(new_value), reason, viewer.user_id, now, version)
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "machine.corrected", resource_type="machine", resource_id=machine_id,
              details={"field_name": field_name, "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason})
    return {
        "id": correction_id, "machine_id": machine_id, "field_name": field_name,
        "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": version,
    }


# ------------------------------------------------------------------ locations

@router.post("/locations/{id}/corrections")
def correct_location(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "locations.manage")
    location_id = validation.parse_id(id, "id")
    field_name, reason, raw_new = _base_body(body, LOCATION_FIELDS)
    if field_name == "location_type":
        new_value = validation.fixed_set(raw_new, "new_value", ("yard", "site", "workshop"))
    elif field_name == "site_name":
        new_value = validation.need_str(raw_new, "new_value", max_len=200)
    else:
        new_value = validation.need_text_allow_empty(raw_new, "new_value", max_len=1000)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        location = tdb.get("locations", location_id)
        if not location:
            raise not_found("location not found")
        old_value = location.get(field_name)
        if _same(old_value, new_value):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        tdb.update_id("locations", location_id, {field_name: new_value})
        updated = tdb.get("locations", location_id)
        machine = tdb.get("machines", int(location["machine_id"]))
        latest = tdb.read("locations", {"machine_id": int(location["machine_id"])}, order="-id", limit=1)
        is_latest = bool(latest and int(latest[0]["id"]) == location_id)
        if is_latest and machine and field_name == "location_type":
            new_status = machine["status"]
            if new_value == "workshop" and machine["status"] not in ("retired", "on_hire"):
                new_status = "in_maintenance"
            elif new_value in ("yard", "site") and machine["status"] == "in_maintenance":
                new_status = "available"
            if new_status != machine["status"]:
                tdb.update_id("machines", int(machine["id"]), {"status": new_status, "updated_at": now})
                tdb.add_version("machine", int(machine["id"]), "status_changed", viewer.user_id, now,
                                old_value={"status": machine["status"]}, new_value={"status": new_status})
        version = tdb.add_version("location", location_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: _shown(old_value)}, new_value={field_name: _shown(new_value)},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("location", location_id, field_name, _shown(old_value),
                                           _shown(new_value), reason, viewer.user_id, now, version)
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "location.corrected", resource_type="location", resource_id=location_id,
              details={"field_name": field_name, "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason})
    return {
        "id": correction_id, "location_id": location_id, "field_name": field_name,
        "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": version,
    }


# ------------------------------------------------------------------ maintenance services

def _parse_service_value(field_name: str, value: Any) -> Any:
    if field_name == "service_date":
        return parse_date(value, "new_value").isoformat()
    if field_name == "meter_reading":
        return validation.need_hours(value, "new_value")
    if field_name == "note":
        return validation.need_text_allow_empty(value, "new_value", max_len=1000)
    raise field_error("field_name", "not a correctable service field")


@router.post("/maintenance-services/{id}/corrections")
def correct_service(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "maintenance.manage")
    service_id = validation.parse_id(id, "id")
    field_name, reason, raw_new = _base_body(body, SERVICE_FIELDS)
    new_value = _parse_service_value(field_name, raw_new)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        service = tdb.get("maintenance_services", service_id)
        if not service:
            raise not_found("maintenance service not found")
        old_value = service.get(field_name)
        if _same(old_value, new_value):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        tdb.update_id("maintenance_services", service_id, {field_name: new_value})
        updated = tdb.get("maintenance_services", service_id)
        schedule = tdb.get("maintenance_schedules", int(service["schedule_id"]))
        next_due_date = next_due_hour = None
        if schedule:
            all_services = tdb.read("maintenance_services", {"schedule_id": int(schedule["id"])})
            all_services.sort(key=lambda s: (s["service_date"], int(s["id"])), reverse=True)
            latest = all_services[0] if all_services else None
            if latest and int(latest["id"]) == service_id:
                tdb.update_id("maintenance_schedules", int(schedule["id"]), {
                    "last_service_date": updated["service_date"],
                    "last_service_hour_meter": updated["meter_reading"],
                    "last_notice_key": None, "updated_at": now,
                })
                tdb.update_id("machines", int(service["machine_id"]), {
                    "hour_meter": updated["meter_reading"], "updated_at": now,
                })
                schedule = tdb.get("maintenance_schedules", int(schedule["id"]))
                next_due_date, next_due_hour = maintenance.next_due_values(
                    schedule.get("interval_hours"), schedule.get("interval_days"),
                    schedule["last_service_date"], schedule["last_service_hour_meter"])
                tdb.add_version("maintenance_schedule", int(schedule["id"]), "service_corrected", viewer.user_id, now,
                                new_value={"last_service_date": schedule["last_service_date"],
                                           "last_service_hour_meter": _shown(schedule["last_service_hour_meter"])},
                                reason=reason)
            else:
                next_due_date, next_due_hour = maintenance.next_due_values(
                    schedule.get("interval_hours"), schedule.get("interval_days"),
                    schedule["last_service_date"], schedule["last_service_hour_meter"])
        version = tdb.add_version("maintenance_service", service_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: _shown(old_value)}, new_value={field_name: _shown(new_value)},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("maintenance_service", service_id, field_name, _shown(old_value),
                                           _shown(new_value), reason, viewer.user_id, now, version)
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "maintenance_service.corrected", resource_type="maintenance_service",
              resource_id=service_id, details={"field_name": field_name, "old_value": _shown(old_value),
                                               "new_value": _shown(new_value), "reason": reason})
    return {
        "id": correction_id, "service_id": service_id, "field_name": field_name,
        "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": version,
        "next_due_date": next_due_date,
        "next_due_hour_meter": float(next_due_hour) if next_due_hour is not None else None,
    }


# ------------------------------------------------------------------ bookings

def _parse_booking_value(field_name: str, value: Any) -> Any:
    if field_name in ("checkout_hour_meter", "checkin_hour_meter"):
        return validation.need_hours(value, "new_value")
    if field_name in ("checked_out_at", "checked_in_at", "expected_return_at"):
        return timeutil.normalize_datetime(value, "new_value")
    if field_name == "site_name":
        return validation.need_str(value, "new_value", max_len=200)
    if field_name == "damage_note":
        return validation.need_text_allow_empty(value, "new_value", max_len=2000)
    raise field_error("field_name", "not a correctable booking field")


@router.post("/bookings/{id}/corrections")
def correct_booking(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    booking_id = validation.parse_id(id, "id")
    field_name, reason, raw_new = _base_body(body, BOOKING_FIELDS)
    new_value = _parse_booking_value(field_name, raw_new)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        old_value = booking.get(field_name)
        if _same(old_value, new_value):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        merged = {**booking, field_name: new_value}
        new_hours = booking.get("rental_hours")
        if merged.get("checked_out_at") and merged.get("checked_in_at"):
            departure = timeutil.parse_datetime(merged["checked_out_at"], "checked_out_at")
            returned = timeutil.parse_datetime(merged["checked_in_at"], "checked_in_at")
            if returned <= departure:
                raise field_error("new_value", "the return time must be after the departure time")
            new_hours = timeutil.hours_between(merged["checked_out_at"], merged["checked_in_at"])
        updates: dict[str, Any] = {field_name: new_value, "updated_at": now}
        if new_hours is not None:
            updates["rental_hours"] = new_hours
        tdb.update_id("bookings", booking_id, updates)
        updated = tdb.get("bookings", booking_id)
        machine = tdb.get("machines", int(booking["machine_id"]))
        if machine and field_name in ("checkin_hour_meter", "checkout_hour_meter"):
            current_meter = D(machine["hour_meter"]) if machine.get("hour_meter") is not None else None
            old_meter = D(old_value) if old_value is not None else None
            if current_meter is None or (old_meter is not None and current_meter == old_meter) or D(new_value) > current_meter:
                tdb.update_id("machines", int(machine["id"]), {"hour_meter": new_value, "updated_at": now})
                tdb.add_version("machine", int(machine["id"]), "meter_corrected", viewer.user_id, now,
                                old_value={"hour_meter": _shown(machine.get("hour_meter"))},
                                new_value={"hour_meter": _shown(new_value)}, reason=reason)
        affected = [int(inv["id"]) for inv in tdb.read("invoices", {"booking_id": booking_id}, order="id")]
        for inv_id in affected:
            tdb.add_version("invoice", inv_id, "affected_by_booking_correction", viewer.user_id, now,
                            new_value={"booking_id": booking_id, "field_name": field_name,
                                       "old_value": _shown(old_value), "new_value": _shown(new_value)},
                            reason=reason)
        version = tdb.add_version("booking", booking_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: _shown(old_value), "rental_hours": _shown(booking.get("rental_hours"))},
                                  new_value={field_name: _shown(new_value), "rental_hours": _shown(updated.get("rental_hours"))},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("booking", booking_id, field_name, _shown(old_value),
                                           _shown(new_value), reason, viewer.user_id, now, version,
                                           extra={"affected_invoice_ids": affected})
        tdb.bump_chat_version(now)
        rental_hours_out = updated.get("rental_hours")
        notice_info = {
            "renter_id": booking["renter_id"],
            "machine_ref": (machine or {}).get("fleet_ref") or str(booking["machine_id"]),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "booking_corrected",
        f"Booking #{booking_id} ({notice_info['machine_ref']}) was corrected",
        f"Booking #{booking_id} for machine {notice_info['machine_ref']} was corrected ({field_name} from "
        f"{_shown(old_value)} to {_shown(new_value)}). Reason: {reason}."
        + (f" Invoice(s) raised from this booking and affected: {', '.join(map(str, affected))}." if affected else ""),
    )
    for inv_id in affected:
        audit_log(viewer.tenant_id, viewer.user_id, "invoice.affected_by_booking_correction", resource_type="invoice",
                  resource_id=inv_id, details={"booking_id": booking_id, "field_name": field_name})
    audit_log(viewer.tenant_id, viewer.user_id, "booking.corrected", resource_type="booking", resource_id=booking_id,
              details={"field_name": field_name, "old_value": _shown(old_value), "new_value": _shown(new_value),
                       "reason": reason, "affected_invoice_ids": affected})
    return {
        "id": correction_id, "booking_id": booking_id, "field_name": field_name,
        "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": version,
        "rental_hours": float(rental_hours_out) if rental_hours_out is not None else None,
        "affected_invoice_ids": affected,
    }


# ------------------------------------------------------------------ contracts

def _parse_contract_value(field_name: str, value: Any) -> Any:
    if field_name == "rate_basis":
        return validation.fixed_set(value, "new_value", ("hourly", "daily", "weekly"))
    if field_name in ("hire_start", "hire_end"):
        return parse_date(value, "new_value").isoformat()
    if field_name == "site_name":
        return validation.need_str(value, "new_value", max_len=200)
    if field_name == "terms":
        return validation.need_str(value, "new_value", max_len=8000)
    raise field_error("field_name", "not a correctable contract field")


@router.post("/contracts/{id}/corrections")
def correct_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "contracts.manage")
    money.require_aud()
    contract_id = validation.parse_id(id, "id")
    field_name, reason, raw_new = _base_body(body, CONTRACT_FIELDS)
    new_value = _parse_contract_value(field_name, raw_new)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = tdb.get("contracts", contract_id)
        if not contract:
            raise not_found("contract not found")
        old_value = contract.get(field_name)
        if _same(old_value, new_value):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        merged = {**contract, field_name: new_value}
        start_df = parse_date(merged["hire_start"])
        end_df = parse_date(merged["hire_end"])
        if end_df < start_df:
            raise field_error("new_value", "the hire end must be on or after the hire start")
        machine = tdb.get("machines", int(contract["machine_id"]))
        updates: dict[str, Any] = {field_name: new_value, "updated_at": now}
        if field_name == "hire_start":
            if not machine or machine.get("deleted"):
                raise not_found("machine not found")
            rate_row = rates.find_rate(tdb, machine["machine_class"], new_value)
            updates.update({
                "hourly_rate": rate_row["hourly_rate"], "daily_rate": rate_row["daily_rate"],
                "weekly_rate": rate_row["weekly_rate"], "rate_effective_from": rate_row["effective_from"],
                "rate_id": rate_row["id"], "rate_source": "catalogue",
            })
        old_status = contract["status"]
        accepted_change = old_status == "accepted"
        new_version = int(contract["version"]) + 1
        returning_to_proposed = old_status in ("proposed", "accepted")
        updates["version"] = new_version
        if returning_to_proposed:
            updates.update({
                "status": "proposed", "proposed_by": viewer.user_id, "proposed_by_role": "owner",
                "accepted_version": None, "accepted_at": None, "acceptance_required": accepted_change,
            })
        else:
            updates["acceptance_required"] = False
        tdb.update_id("contracts", contract_id, updates)
        updated = tdb.get("contracts", contract_id)
        tdb.insert("contract_versions", {
            "contract_id": contract_id, "version": new_version, "proposed_by": updated["proposed_by"],
            "proposed_by_role": updated.get("proposed_by_role"), "created_at": now,
            "rate_basis": updated["rate_basis"], "hourly_rate": updated["hourly_rate"],
            "daily_rate": updated["daily_rate"], "weekly_rate": updated["weekly_rate"],
            "rate_effective_from": updated.get("rate_effective_from"), "rate_id": updated.get("rate_id"),
            "hire_start": updated["hire_start"], "hire_end": updated["hire_end"],
            "site_name": updated["site_name"], "terms": updated["terms"],
            "decision": "corrected", "reason": reason,
        })
        affected = [int(inv["id"]) for inv in tdb.read("invoices", {"contract_id": contract_id}, order="id")]
        for inv_id in affected:
            tdb.add_version("invoice", inv_id, "affected_by_contract_correction", viewer.user_id, now,
                            new_value={"contract_id": contract_id, "field_name": field_name,
                                       "old_value": _shown(old_value), "new_value": _shown(new_value)},
                            reason=reason)
        version = tdb.add_version("contract", contract_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: _shown(old_value)}, new_value={field_name: _shown(new_value)},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("contract", contract_id, field_name, _shown(old_value),
                                           _shown(new_value), reason, viewer.user_id, now, version,
                                           extra={"acceptance_required": accepted_change, "affected_invoice_ids": affected})
        tdb.bump_chat_version(now)
        contract_number = updated["contract_number"]
        renter_id = updated["renter_id"]
        now_proposed = returning_to_proposed
        rate_effective_from = updated.get("rate_effective_from")
        contract_version = int(updated["version"])
    if now_proposed:
        from . import state as state_mod
        state_mod.contract_version_proposed(viewer.tenant_id, contract_id, new_version)
        subject = f"Rental contract {contract_number} was corrected: a new acceptance is needed"
        message = (
            f"The owner corrected {field_name} on rental contract {contract_number}; it returns to proposed at version "
            f"{new_version} for a new renter acceptance. "
            + (f"Invoices already raised ({', '.join(map(str, affected))}) stay as raised until the owner corrects or credits each one. " if affected else "")
            + "Read the contract and accept, refuse or counter it."
        )
        notifications.raise_notice(viewer.tenant_id, renter_id, "contract_proposed", subject, message)
    for inv_id in affected:
        audit_log(viewer.tenant_id, viewer.user_id, "invoice.affected_by_contract_correction", resource_type="invoice",
                  resource_id=inv_id, details={"contract_id": contract_id, "field_name": field_name})
    audit_log(viewer.tenant_id, viewer.user_id, "contract.corrected", resource_type="contract", resource_id=contract_id,
              details={"field_name": field_name, "old_value": _shown(old_value), "new_value": _shown(new_value),
                       "reason": reason, "acceptance_required": accepted_change, "affected_invoice_ids": affected})
    return {
        "id": correction_id, "contract_id": contract_id, "field_name": field_name,
        "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": contract_version,
        "acceptance_required": accepted_change, "affected_invoice_ids": affected,
    }


# ------------------------------------------------------------------ invoices

def _parse_invoice_value(field_name: str, value: Any) -> Any:
    if field_name == "invoice_number":
        return validation.need_str(value, "new_value", max_len=80)
    if field_name == "issue_date":
        return parse_date(value, "new_value").isoformat()
    if field_name == "line_quantity":
        return validation.need_decimal(value, "new_value", places=4, positive=True)
    if field_name == "line_unit_rate":
        return validation.need_money(value, "new_value")
    if field_name == "line_description":
        return validation.need_str(value, "new_value", max_len=500)
    raise field_error("field_name", "not a correctable invoice field")


@router.post("/invoices/{id}/corrections")
def correct_invoice(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "invoices.manage")
    invoice_id = validation.parse_id(id, "id")
    field_name, reason, raw_new = _base_body(body, INVOICE_FIELDS)
    new_value = _parse_invoice_value(field_name, raw_new)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        invoice = tdb.get("invoices", invoice_id)
        if not invoice:
            raise not_found("invoice not found")
        if invoice["status"] == "cancelled":
            raise conflict("a cancelled invoice takes no correction", current_state=invoice_state(tdb, invoice))
        old_value = invoice.get(field_name)
        if _same(old_value, new_value):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        if field_name == "invoice_number":
            for other in tdb.read("invoices", {"invoice_number": new_value}):
                if int(other["id"]) != invoice_id:
                    raise field_error("new_value", "invoice_number: another invoice already has this invoice number")
        figures_before = invoice_balance_summary(tdb, invoice)
        quantity = D(new_value) if field_name == "line_quantity" else D(invoice["line_quantity"])
        unit_rate = q2(new_value) if field_name == "line_unit_rate" else q2(invoice["line_unit_rate"])
        description = new_value if field_name == "line_description" else invoice["line_description"]
        money.require_aud()
        tax_rate = money.tax_rate()
        subtotal = formula.line_subtotal(quantity, unit_rate)
        gst, total = formula.gst_and_total(subtotal, tax_rate)
        if total < figures_before["net_paid"]:
            raise conflict(
                f"the corrected total {total} would be below the net payments already recorded ({figures_before['net_paid']})",
                current_state=invoice_state(tdb, invoice),
            )
        if total < figures_before["credits_total"]:
            raise conflict(
                f"the corrected total {total} would be below the credit notes already linked to this invoice ({figures_before['credits_total']})",
                current_state=invoice_state(tdb, invoice),
            )
        updates = {
            field_name: new_value, "line_quantity": quantity, "line_unit_rate": unit_rate,
            "line_description": description, "hire_subtotal": subtotal, "gst_amount": gst,
            "total_amount": total, "updated_at": now,
        }
        tdb.update_id("invoices", invoice_id, updates)
        line_rows = tdb.read("invoice_lines", {"invoice_id": invoice_id}, order="id", limit=1)
        if line_rows:
            tdb.update_id("invoice_lines", int(line_rows[0]["id"]), {
                "description": description, "line_quantity": quantity, "unit_rate": unit_rate,
                "line_subtotal": subtotal,
            })
        updated = tdb.get("invoices", invoice_id)
        figures_after = invoice_balance_summary(tdb, updated)
        if figures_after["status"] != updated["status"]:
            tdb.update_id("invoices", invoice_id, {"status": figures_after["status"]})
        version = tdb.add_version("invoice", invoice_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: _shown(old_value), "hire_subtotal": _shown(invoice["hire_subtotal"]),
                                             "gst_amount": _shown(invoice["gst_amount"]), "total_amount": _shown(invoice["total_amount"])},
                                  new_value={field_name: _shown(new_value), "hire_subtotal": _shown(subtotal),
                                             "gst_amount": _shown(gst), "total_amount": _shown(total)},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("invoice", invoice_id, field_name, _shown(old_value),
                                           _shown(new_value), reason, viewer.user_id, now, version)
        tdb.bump_chat_version(now)
        notice_info = {
            "renter_id": updated["renter_id"], "invoice_number": updated["invoice_number"],
            "total": _shown(total), "gst": _shown(gst), "balance": _shown(figures_after["balance"]),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "invoice_corrected",
        f"Invoice {notice_info['invoice_number']} was corrected",
        f"Invoice {notice_info['invoice_number']} was corrected ({field_name}): hire subtotal {money.money_str(subtotal)} {money.currency()}, "
        f"GST {money.money_str(gst)} {money.currency()}, total {money.money_str(total)} {money.currency()}, balance {money.money_str(figures_after['balance'])} {money.currency()}. "
        "Payment is only recorded by Fleet101; no money is moved by this product.",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "invoice.corrected", resource_type="invoice", resource_id=invoice_id,
              details={"field_name": field_name, "old_value": _shown(old_value), "new_value": _shown(new_value),
                       "reason": reason, "total_amount": _shown(total), "gst_amount": _shown(gst)})
    return {
        "id": correction_id, "invoice_id": invoice_id, "field_name": field_name,
        "old_value": _shown(old_value), "new_value": _shown(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": version,
        "hire_subtotal": num(subtotal), "gst_amount": num(gst), "total_amount": num(total),
        "balance": num(figures_after["balance"]),
    }
