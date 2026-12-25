"""Machine out and machine in: the booking lifecycle.

POST /bookings reserves a machine for a renter (scheduled hold). One open booking per machine
is intended; the check and the insert share one transaction and a stable idempotency key makes
a double press count once. Depart records the departure time and handover meter, puts the
machine on hire and writes a site location. Check-in needs the closing meter and return time,
calculates the rental hours, makes the machine available and writes a yard location. Cancel
releases a scheduled hold before the machine leaves. Close locks a returned hire: a closed
booking takes no new work except an owner correction. The overdue notice is an owner action
allowed once the user's now is past expected_return_at plus FLEET101_OVERDUE_GRACE_HOURS.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, locations, notifications, scope, state, timeutil, validation, workflows
from .errors import conflict, field_error, not_found
from .money import num
from .scope import Viewer, require_owner

router = APIRouter()

BOOKING_STATUSES = ("scheduled", "on_hire", "returned", "closed", "cancelled")


def is_overdue(booking: dict[str, Any], now: datetime | None = None) -> bool:
    if booking.get("status") != "on_hire":
        return False
    now = now or timeutil.now()
    expected = timeutil.parse_datetime(booking["expected_return_at"], "expected_return_at")
    grace = timeutil.grace_hours()
    return now > expected + timedelta(hours=float(grace))


def booking_reply(booking: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    return {
        "id": booking["id"], "machine_id": booking["machine_id"], "renter_id": booking["renter_id"],
        "site_name": booking["site_name"], "status": booking["status"],
        "checked_out_at": booking.get("checked_out_at"),
        "checkout_hour_meter": float(booking["checkout_hour_meter"]) if booking.get("checkout_hour_meter") is not None else None,
        "expected_return_at": booking["expected_return_at"],
        "checked_in_at": booking.get("checked_in_at"),
        "checkin_hour_meter": float(booking["checkin_hour_meter"]) if booking.get("checkin_hour_meter") is not None else None,
        "damage_note": booking.get("damage_note"),
        "rental_hours": float(booking["rental_hours"]) if booking.get("rental_hours") is not None else None,
        "overdue": is_overdue(booking, now),
    }


@router.post("/bookings")
def create_booking(request: Request, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    validation.require_fields(body, ["machine_id", "renter_id", "site_name", "expected_return_at"])
    machine_id = validation.parse_id(body.get("machine_id"), "machine_id")
    renter_id = validation.need_str(body.get("renter_id"), "renter_id", max_len=128)
    site_name = validation.need_str(body.get("site_name"), "site_name", max_len=200)
    expected_return_at = timeutil.normalize_datetime(body.get("expected_return_at"), "expected_return_at")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        key = db.idempotency_key(request=request, route="POST /bookings", tenant_id=viewer.tenant_id,
                                 user_id=viewer.user_id, body={
                                     "machine_id": machine_id, "renter_id": renter_id,
                                     "site_name": site_name, "expected_return_at": expected_return_at,
                                 })
        hit = tdb.idempotent_hit(key)
        if hit:
            existing = tdb.get("bookings", int(hit["resource_id"]))
            raise conflict("this booking request was already made once; the booking stands as follows",
                           current_state=booking_reply(existing) if existing else None)
        scope.require_renter_contact(tdb, renter_id)
        machine = tdb.get("machines", machine_id)
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        workflows.check_machine_bookable(tdb, machine)
        booking_id = tdb.insert("bookings", {
            "machine_id": machine_id, "renter_id": renter_id, "site_name": site_name,
            "expected_return_at": expected_return_at, "status": "scheduled",
            "checked_out_at": None, "checkout_hour_meter": None, "checked_in_at": None,
            "checkin_hour_meter": None, "damage_note": None, "rental_hours": None,
            "overdue_notified_at": None, "cancelled_at": None, "cancel_reason": None,
            "closed_at": None, "close_reason": None, "contract_id": None,
            "created_by": viewer.user_id, "created_at": now, "updated_at": now,
        })
        tdb.idempotent_save(key, "POST /bookings", "booking", booking_id, now)
        row = tdb.get("bookings", booking_id)
        tdb.add_version("booking", booking_id, "created", viewer.user_id, now, new_value=booking_reply(row))
        tdb.bump_chat_version(now)
    state.booking_created(viewer.tenant_id, booking_id)
    audit_log(viewer.tenant_id, viewer.user_id, "booking.created", resource_type="booking", resource_id=booking_id,
              details={"machine_id": machine_id, "renter_id": renter_id, "site_name": site_name})
    reply = booking_reply(row)
    return {
        "id": reply["id"], "machine_id": reply["machine_id"], "renter_id": reply["renter_id"],
        "site_name": reply["site_name"], "expected_return_at": reply["expected_return_at"],
        "status": reply["status"], "checked_out_at": reply["checked_out_at"],
        "rental_hours": reply["rental_hours"], "overdue": reply["overdue"],
    }


@router.post("/bookings/{id}/depart")
def depart_booking(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    booking_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["checked_out_at", "checkout_hour_meter"])
    checked_out_at = timeutil.normalize_datetime(body.get("checked_out_at"), "checked_out_at")
    checkout_meter = validation.need_hours(body.get("checkout_hour_meter"), "checkout_hour_meter")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    repeated = False
    with db.transaction(viewer.tenant_id) as tdb:
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        if booking["status"] == "on_hire" and booking.get("checked_out_at") == checked_out_at \
                and Decimal(str(booking.get("checkout_hour_meter"))) == checkout_meter:
            repeated = True
            row = booking
        else:
            if booking["status"] != "scheduled":
                raise conflict("only a scheduled booking can depart; the booking stands as follows",
                               current_state=booking_reply(booking))
            machine = tdb.get("machines", int(booking["machine_id"]))
            if not machine or machine.get("deleted"):
                raise conflict("the booking's machine is no longer in the active register",
                               current_state=booking_reply(booking))
            workflows.check_machine_departable(tdb, machine, booking)
            departure_day = timeutil.day_of(checked_out_at).isoformat()
            accepted_contract, _ = workflows.contract_covering(
                tdb, int(booking["machine_id"]), booking["renter_id"], departure_day)
            tdb.update_id("bookings", booking_id, {
                "status": "on_hire", "checked_out_at": checked_out_at,
                "checkout_hour_meter": checkout_meter,
                "contract_id": accepted_contract["id"] if accepted_contract else booking.get("contract_id"),
                "updated_at": now,
            })
            tdb.update_id("machines", int(booking["machine_id"]), {
                "status": "on_hire", "hour_meter": checkout_meter, "updated_at": now,
            })
            updated_machine = {**machine, "status": "on_hire", "hour_meter": checkout_meter}
            locations.record_location(tdb, updated_machine, "site", booking["site_name"],
                                      "Machine departed on hire", viewer.user_id, now)
            tdb.add_version("booking", booking_id, "departed", viewer.user_id, now,
                            old_value={"status": "scheduled"}, new_value={"status": "on_hire", "checked_out_at": checked_out_at})
            tdb.add_version("machine", int(booking["machine_id"]), "status_changed", viewer.user_id, now,
                            old_value={"status": machine["status"]}, new_value={"status": "on_hire"})
            tdb.bump_chat_version(now)
            row = tdb.get("bookings", booking_id)
    if not repeated:
        state.booking_departed(viewer.tenant_id, booking_id)
        audit_log(viewer.tenant_id, viewer.user_id, "booking.departed", resource_type="booking", resource_id=booking_id,
                  details={"checked_out_at": checked_out_at})
    return {
        "id": row["id"], "status": row["status"], "checked_out_at": row["checked_out_at"],
        "checkout_hour_meter": num(row["checkout_hour_meter"]),
    }


@router.post("/bookings/{id}/cancel")
def cancel_booking(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    booking_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        if booking["status"] != "scheduled":
            raise conflict("only a scheduled booking can be cancelled before departure; once departed, check-in is the only way out",
                           current_state=booking_reply(booking))
        tdb.update_id("bookings", booking_id, {
            "status": "cancelled", "cancelled_at": now, "cancel_reason": reason, "updated_at": now,
        })
        row = tdb.get("bookings", booking_id)
        tdb.add_version("booking", booking_id, "cancelled", viewer.user_id, now,
                        old_value={"status": "scheduled"}, new_value={"status": "cancelled"}, reason=reason)
        tdb.bump_chat_version(now)
    state.booking_cancelled(viewer.tenant_id, booking_id)
    audit_log(viewer.tenant_id, viewer.user_id, "booking.cancelled", resource_type="booking", resource_id=booking_id,
              details={"reason": reason})
    return {"id": booking_id, "status": row["status"], "cancelled_at": row["cancelled_at"]}


@router.post("/bookings/{id}/check-in")
def checkin_booking(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    booking_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["checkin_hour_meter", "checked_in_at"])
    checkin_meter = validation.need_hours(body.get("checkin_hour_meter"), "checkin_hour_meter")
    checked_in_at = timeutil.normalize_datetime(body.get("checked_in_at"), "checked_in_at")
    damage_note = None
    if validation.has(body, "damage_note"):
        damage_note = validation.need_text_allow_empty(body.get("damage_note"), "damage_note", max_len=2000)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    repeated = False
    with db.transaction(viewer.tenant_id) as tdb:
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        if booking["status"] == "returned" and booking.get("checked_in_at") == checked_in_at \
                and Decimal(str(booking.get("checkin_hour_meter"))) == checkin_meter:
            repeated = True
            row = booking
        else:
            if booking["status"] != "on_hire":
                raise conflict("only an on-hire booking can be checked in; the booking stands as follows",
                               current_state=booking_reply(booking))
            if not booking.get("checked_out_at"):
                raise conflict("this booking has no departure time recorded", current_state=booking_reply(booking))
            departure = timeutil.parse_datetime(booking["checked_out_at"], "checked_out_at")
            returned = timeutil.parse_datetime(checked_in_at, "checked_in_at")
            if returned <= departure:
                raise field_error("checked_in_at", "the return time must be after the departure time")
            hours = timeutil.hours_between(booking["checked_out_at"], checked_in_at)
            machine = tdb.get("machines", int(booking["machine_id"]))
            if not machine:
                raise conflict("the booking's machine is not in the register", current_state=booking_reply(booking))
            tdb.update_id("bookings", booking_id, {
                "status": "returned", "checked_in_at": checked_in_at, "checkin_hour_meter": checkin_meter,
                "damage_note": damage_note, "rental_hours": hours, "updated_at": now,
            })
            new_machine_status = "available" if machine["status"] == "on_hire" else machine["status"]
            tdb.update_id("machines", int(booking["machine_id"]), {
                "status": new_machine_status, "hour_meter": checkin_meter, "updated_at": now,
            })
            updated_machine = {**machine, "status": new_machine_status, "hour_meter": checkin_meter}
            locations.record_location(tdb, updated_machine, "yard", machine.get("home_yard") or "Yard",
                                      "Machine checked in", viewer.user_id, now)
            tdb.add_version("booking", booking_id, "checked_in", viewer.user_id, now,
                            old_value={"status": "on_hire"},
                            new_value={"status": "returned", "checked_in_at": checked_in_at,
                                       "checkin_hour_meter": str(checkin_meter), "rental_hours": str(hours)})
            if new_machine_status != machine["status"]:
                tdb.add_version("machine", int(booking["machine_id"]), "status_changed", viewer.user_id, now,
                                old_value={"status": machine["status"]}, new_value={"status": new_machine_status})
            tdb.bump_chat_version(now)
            row = tdb.get("bookings", booking_id)
    if not repeated:
        state.booking_checked_in(viewer.tenant_id, booking_id)
        audit_log(viewer.tenant_id, viewer.user_id, "booking.checked_in", resource_type="booking", resource_id=booking_id,
                  details={"checked_in_at": checked_in_at, "rental_hours": str(row.get("rental_hours"))})
    return {
        "id": row["id"], "status": row["status"], "checked_in_at": row["checked_in_at"],
        "checkin_hour_meter": num(row["checkin_hour_meter"]),
        "rental_hours": num(row["rental_hours"]) if row.get("rental_hours") is not None else None,
        "damage_note": row.get("damage_note"),
    }


@router.post("/bookings/{id}/close")
def close_booking(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    booking_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        if booking["status"] != "returned":
            raise conflict("only a returned booking can be closed; the booking stands as follows",
                           current_state=booking_reply(booking))
        tdb.update_id("bookings", booking_id, {
            "status": "closed", "closed_at": now, "close_reason": reason, "updated_at": now,
        })
        tdb.add_version("booking", booking_id, "closed", viewer.user_id, now,
                        old_value={"status": "returned"}, new_value={"status": "closed"}, reason=reason)
        tdb.bump_chat_version(now)
    state.booking_closed(viewer.tenant_id, booking_id)
    audit_log(viewer.tenant_id, viewer.user_id, "booking.closed", resource_type="booking", resource_id=booking_id,
              details={"reason": reason})
    return {"id": booking_id, "status": "closed", "closed_at": now}


@router.post("/bookings/{id}/overdue-notice")
def overdue_notice(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "bookings.manage")
    booking_id = validation.parse_id(id, "id")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    should_notify = False
    with db.transaction(viewer.tenant_id) as tdb:
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        if booking["status"] != "on_hire":
            raise conflict("an overdue notice is only for an on-hire booking", current_state=booking_reply(booking))
        if not is_overdue(booking):
            grace = timeutil.grace_hours()
            raise conflict(f"this hire is not overdue yet: it is only overdue after the expected return plus {grace} hours",
                           current_state=booking_reply(booking))
        if booking.get("overdue_notified_at"):
            row = booking
        else:
            tdb.update_id("bookings", booking_id, {"overdue_notified_at": now, "updated_at": now})
            row = tdb.get("bookings", booking_id)
            tdb.add_version("booking", booking_id, "overdue_notified", viewer.user_id, now,
                            new_value={"overdue_notified_at": now})
            tdb.bump_chat_version(now)
            machine = tdb.get("machines", int(booking["machine_id"]))
            should_notify = True
            fleet_ref = machine["fleet_ref"] if machine else str(booking["machine_id"])
            site_name = booking["site_name"]
            expected = booking["expected_return_at"]
            renter_id = booking["renter_id"]
    notification_sent = False
    if should_notify:
        subject = f"Hire overdue: {fleet_ref} at {site_name}"
        message = (
            f"The hire of machine {fleet_ref} at {site_name} was expected back at {expected}. "
            "It is now overdue. Please contact us to arrange its return."
        )
        notice_id = notifications.raise_notice(viewer.tenant_id, renter_id, "booking_overdue", subject, message)
        notification_sent = bool(notice_id)
        audit_log(viewer.tenant_id, viewer.user_id, "booking.overdue_notified", resource_type="booking", resource_id=booking_id,
                  details={"notice_id": notice_id})
    return {
        "id": booking_id, "overdue": True, "overdue_notified_at": row.get("overdue_notified_at"),
        "notification_sent": notification_sent,
    }


@router.get("/bookings/{id}")
def read_booking(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    booking_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "bookings.read")
    tdb = db.tenant_db(viewer.tenant_id)
    booking = scope.require_booking_view(tdb, viewer, booking_id)
    return booking_reply(booking)


@router.get("/bookings")
def list_bookings(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    scope.require_any(viewer, "bookings.read")
    machine_raw = validation.query_or_none(request, "machine_id")
    status = validation.query_or_none(request, "status")
    if status is not None:
        validation.fixed_set(status, "status", BOOKING_STATUSES)
    where: dict[str, Any] = {}
    if machine_raw is not None:
        where["machine_id"] = validation.parse_id(machine_raw, "machine_id")
    if status is not None:
        where["status"] = status
    if not viewer.is_owner:
        where["renter_id"] = viewer.user_id
    rows = db.tenant_db(viewer.tenant_id).read("bookings", where or None, order="-id")
    bookings = [booking_reply(r) for r in rows]
    return {"bookings": bookings, "count": len(bookings)}
