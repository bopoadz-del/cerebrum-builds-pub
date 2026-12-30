"""Booking create, read, list, day change, cancel, deposit-taken and availability.

One transaction checks overlap with taken days named, repair days, another open
hire, closed customer and date order; a retry conflict explains how days
stand; cancellation is before hand-out with reason, returns any recorded
counter deposit once and notifies the customer; availability excludes booked,
out, repair and retired tools.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException

from app import audit_log, board, clock, db, money, notify, security
from app.security import CurrentUser, get_current_user

router = APIRouter()

BOOKING_STATUSES = ("booked", "handed_out", "cancelled", "expired")


def _currency() -> str:
    try:
        return money.currency()
    except money.MoneySettingError as exc:
        raise HTTPException(status_code=503, detail=f"Money setting '{exc.setting}' is not set")


def _hours(booking: dict, today: date | None = None) -> str:
    status = db.booking_effective_status(booking, today)
    if status == "booked":
        return "booked"
    return status


def booking_out(booking: dict, today: date | None = None, block_reason: str | None = None) -> dict:
    return {
        "booking_id": booking["booking_id"],
        "reference": booking.get("reference"),
        "customer_id": booking["customer_id"],
        "tool_id": booking["tool_id"],
        "from_date": booking.get("from_date"),
        "to_date": booking.get("to_date"),
        "status": _hours(booking, today),
        "daily_price": money.fmt(booking.get("daily_price")),
        "deposit_due": money.fmt(booking.get("deposit_due")),
        "deposit_taken_amount": money.fmt(booking.get("deposit_taken_amount")) if booking.get("deposit_taken_amount") is not None else None,
        "deposit_taken_at": booking.get("deposit_taken_at"),
        "hire_id": booking.get("hire_id"),
        "cancel_reason": booking.get("cancel_reason"),
        "block_reason": block_reason,
    }


def _booking_or_404(database, shop_id: str, booking_id: str) -> dict:
    row = db.one(database, "bookings", {"shop_id": shop_id, "booking_id": booking_id})
    if row is None:
        raise HTTPException(status_code=404, detail="booking not found")
    return row


def overlap_taken_days(database, shop_id: str, tool_id: str, start: date, end: date, exclude_booking: str | None = None, today: date | None = None) -> list[str]:
    day = today or clock.today()
    taken: set[str] = set()
    for other in database.read("bookings", {"shop_id": shop_id, "tool_id": tool_id}, order="id"):
        if exclude_booking and other["booking_id"] == exclude_booking:
            continue
        if db.booking_effective_status(other, day) != "booked":
            continue
        other_start, other_end = other.get("from_date"), other.get("to_date")
        if other_start is None or other_end is None:
            continue
        if other_start <= end and other_end >= start:
            for taken_day in db.booking_taken_days(other):
                d = date.fromisoformat(taken_day)
                if start <= d <= end:
                    taken.add(taken_day)
    return sorted(taken)


def repair_days_overlapping(database, shop_id: str, tool_id: str, start: date, end: date) -> list[dict]:
    out = []
    for repair in database.read("repairs", {"shop_id": shop_id, "tool_id": tool_id}, order="id"):
        in_date = repair.get("in_date")
        out_date = repair.get("out_date")
        if in_date is None:
            continue
        if in_date <= end and (out_date is None or out_date >= start):
            out.append(repair)
    return out


def validate_tool_for_days(database, shop_id: str, tool: dict, start: date, end: date) -> None:
    if tool.get("status") == "retired":
        raise HTTPException(status_code=409, detail=f"tool {tool.get('number')} is retired and cannot be booked")
    repairs = repair_days_overlapping(database, shop_id, tool["tool_id"], start, end)
    if repairs or tool.get("status") == "in_repair":
        days = []
        for r in repairs:
            r_end = r.get("out_date") or end
            cursor = max(start, r["in_date"])
            last = min(end, r_end)
            while cursor <= last:
                days.append(cursor.isoformat())
                cursor = date.fromordinal(cursor.toordinal() + 1)
        detail = f"tool {tool.get('number')} is in repair on these days: {', '.join(sorted(set(days))) or 'now'}"
        raise HTTPException(status_code=409, detail=detail)
    open_hires = board.open_hires_for_tool(database, shop_id, tool["tool_id"])
    if open_hires:
        raise HTTPException(status_code=409, detail=f"tool {tool.get('number')} is still out on an open hire")


@router.post("/api/bookings", status_code=201)
def create_booking(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "bookings.manage")
    customer_id = security.required_text(payload, "customer_id")
    tool_id = security.required_text(payload, "tool_id")
    start = security.date_field(payload.get("from_date"), "from_date")
    end = security.date_field(payload.get("to_date"), "to_date")
    if start > end:
        raise security.unprocessable("Field 'from_date' cannot be after 'to_date'")
    today = clock.today()

    def write(t):
        tool = db.one(t, "tools", {"shop_id": shop_id, "tool_id": tool_id})
        if tool is None:
            raise HTTPException(status_code=404, detail="tool not found")
        customer = db.one(t, "customers", {"shop_id": shop_id, "customer_id": customer_id})
        if customer is None:
            raise HTTPException(status_code=404, detail="customer not found")
        if (customer.get("status") or "") == "closed":
            raise HTTPException(status_code=409, detail="this customer is closed and takes no new booking")
        if not (customer.get("name") or "").strip() or not (customer.get("phone") or "").strip():
            raise security.unprocessable("a customer needs a name and a phone before a booking")
        # The same booking sent twice makes one booking.
        for existing in t.read("bookings", {"shop_id": shop_id, "tool_id": tool_id}, order="id"):
            if (
                existing.get("customer_id") == customer_id
                and existing.get("from_date") == start
                and existing.get("to_date") == end
                and db.booking_effective_status(existing, today) == "booked"
            ):
                return existing, False
        validate_tool_for_days(t, shop_id, tool, start, end)
        taken = overlap_taken_days(t, shop_id, tool_id, start, end, today=today)
        if taken:
            raise HTTPException(
                status_code=409,
                detail=f"tool {tool.get('number')} is already booked on: {', '.join(taken)}; the days now stand like this",
            )
        reference = db.next_reference(t, "bookings", shop_id, "booking_id", "BK")
        booking_id = db.new_id("bk")
        now = clock.now_utc()
        row = {
            "booking_id": booking_id,
            "shop_id": shop_id,
            "reference": reference,
            "customer_id": customer_id,
            "tool_id": tool_id,
            "from_date": start,
            "to_date": end,
            "status": "booked",
            "daily_price": money.dec(tool.get("daily_price")),
            "deposit_due": money.dec(tool.get("deposit")),
            "deposit_taken_amount": None,
            "deposit_taken_by": None,
            "deposit_taken_at": None,
            "hire_id": None,
            "cancel_reason": None,
            "cancelled_by": None,
            "cancelled_at": None,
            "deposit_returned_amount": None,
            "created_by": user.user_id,
            "created_at": now,
            "updated_at": now,
        }
        t.insert("bookings", row)
        return row, True

    try:
        row, created = db.transaction(write)
    except db.Conflict:
        database = db.get_db()
        taken = overlap_taken_days(database, shop_id, tool_id, start, end, today=today)
        detail = "another booking was made at the same moment; the days now stand like this"
        if taken:
            detail = f"{detail}: {', '.join(taken)}"
        raise HTTPException(status_code=409, detail=detail)
    if created:
        audit_log.record(
            shop_id,
            user.user_id,
            "booking.created",
            "booking",
            row["booking_id"],
            {"reference": row["reference"], "tool_id": tool_id, "customer_id": customer_id, "from": start.isoformat(), "to": end.isoformat()},
        )
    return booking_out(row, today)


@router.get("/api/bookings")
def list_bookings(status: str | None = None, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "bookings.manage")
    chosen = None
    if status is not None and str(status).strip():
        chosen = security.fixed_choice(status, "status", BOOKING_STATUSES)
    database = db.get_db()
    today = clock.today()
    out = []
    for row in database.read("bookings", {"shop_id": shop_id}, order="id"):
        effective = db.booking_effective_status(row, today)
        if chosen and effective != chosen:
            continue
        out.append(booking_out(row, today))
    return {"bookings": out, "count": len(out)}


@router.get("/api/bookings/{booking_id}")
def read_booking(booking_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "bookings.manage")
    database = db.get_db()
    row = _booking_or_404(database, shop_id, booking_id)
    today = clock.today()
    blockers = board.handout_blockers(database, shop_id, row, today)
    return booking_out(row, today, blockers["block_reason"])


@router.patch("/api/bookings/{booking_id}/days")
def change_booking_days(booking_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "bookings.manage")
    start = security.date_field(payload.get("from_date"), "from_date")
    end = security.date_field(payload.get("to_date"), "to_date")
    if start > end:
        raise security.unprocessable("Field 'from_date' cannot be after 'to_date'")
    today = clock.today()

    def write(t):
        booking = db.one(t, "bookings", {"shop_id": shop_id, "booking_id": booking_id})
        if booking is None:
            raise HTTPException(status_code=404, detail="booking not found")
        status = db.booking_effective_status(booking, today)
        if status == "handed_out" or booking.get("hire_id"):
            raise HTTPException(status_code=409, detail="after hand-out the hire's dates stand; a change is a hire correction")
        if status == "cancelled":
            raise HTTPException(status_code=409, detail="a cancelled booking cannot be changed")
        if status == "expired":
            raise HTTPException(status_code=409, detail="this booking has expired")
        tool = db.one(t, "tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]})
        if tool is None:
            raise HTTPException(status_code=404, detail="tool not found")
        validate_tool_for_days(t, shop_id, tool, start, end)
        taken = overlap_taken_days(t, shop_id, booking["tool_id"], start, end, exclude_booking=booking_id, today=today)
        if taken:
            raise HTTPException(
                status_code=409,
                detail=f"tool {tool.get('number')} is already booked on: {', '.join(taken)}; the days now stand like this",
            )
        old = (booking.get("from_date"), booking.get("to_date"))
        t.update(
            "bookings",
            {"from_date": start, "to_date": end, "updated_at": clock.now_utc()},
            {"shop_id": shop_id, "booking_id": booking_id},
        )
        return old

    try:
        old = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another change was in the way; the days now stand as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "booking.days_changed",
        "booking",
        booking_id,
        {"old_from": str(old[0]), "old_to": str(old[1]), "new_from": start.isoformat(), "new_to": end.isoformat()},
    )
    database = db.get_db()
    row = _booking_or_404(database, shop_id, booking_id)
    return {"booking_id": booking_id, "from_date": start, "to_date": end, "status": db.booking_effective_status(row, today)}


@router.post("/api/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "bookings.manage")
    reason = security.required_text(payload, "reason")
    today = clock.today()

    def write(t):
        booking = db.one(t, "bookings", {"shop_id": shop_id, "booking_id": booking_id})
        if booking is None:
            raise HTTPException(status_code=404, detail="booking not found")
        status = db.booking_effective_status(booking, today)
        if status == "handed_out" or booking.get("hire_id"):
            raise HTTPException(status_code=409, detail="a booking handed out is not cancelled afterwards")
        if status == "cancelled":
            raise HTTPException(status_code=409, detail="this booking is already cancelled")
        if status == "expired":
            raise HTTPException(status_code=409, detail="this booking has expired and is not cancelled")
        deposit_amount = booking.get("deposit_taken_amount")
        returned = money.dec(deposit_amount) if deposit_amount is not None else money.ZERO
        now = clock.now_utc()
        t.update(
            "bookings",
            {
                "status": "cancelled",
                "cancel_reason": reason,
                "cancelled_by": user.user_id,
                "cancelled_at": now,
                "deposit_taken_amount": None,
                "deposit_returned_amount": returned if returned > money.ZERO else None,
                "updated_at": now,
            },
            {"shop_id": shop_id, "booking_id": booking_id},
        )
        customer = db.one(t, "customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}) or {}
        tool = db.one(t, "tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}) or {}
        return returned, customer, tool, booking

    try:
        returned, customer, tool, booking = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another change was in the way; the booking now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "booking.cancelled",
        "booking",
        booking_id,
        {"reason": reason, "deposit_returned": money.fmt(returned)},
    )
    email = customer.get("email")
    if notify.looks_like_email(email):
        try:
            currency = _currency()
            note = (
                f"Your booking {booking.get('reference')} for tool {tool.get('number')} has been cancelled. "
                f"Reason: {reason}. "
            )
            if returned > money.ZERO:
                note += (
                    f"The deposit of {money.fmt(returned)} {currency} recorded at the counter is returned to you once at the counter. "
                )
            note += "HireDesk records deposits and repayments and does not hold or move money."
            notify.send_email_notice(
                shop_id,
                kind="booking_cancelled",
                to_email=email,
                subject=f"Booking {booking.get('reference')} cancelled",
                body=note,
            )
        except Exception:  # noqa: BLE001 - never block the cancellation
            pass
    return {
        "booking_id": booking_id,
        "status": "cancelled",
        "reason": reason,
        "deposit_returned_amount": money.fmt(returned),
    }


@router.get("/api/availability")
def availability(from_date: str | None = None, to_date: str | None = None, tool_number: str | None = None, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "tools.read")
    if from_date is None or not str(from_date).strip():
        raise security.unprocessable("Field 'from_date' is required")
    if to_date is None or not str(to_date).strip():
        raise security.unprocessable("Field 'to_date' is required")
    start = security.date_field(from_date, "from_date")
    end = security.date_field(to_date, "to_date")
    if start > end:
        raise security.unprocessable("Field 'from_date' cannot be after 'to_date'")
    today = clock.today()
    database = db.get_db()
    term = (tool_number or "").strip().lower()
    free: list[dict] = []
    for tool in database.read("tools", {"shop_id": shop_id}, order="id"):
        if tool.get("status") == "retired":
            continue
        if term and term not in (tool.get("number") or "").lower():
            continue
        if board.open_hires_for_tool(database, shop_id, tool["tool_id"]):
            continue
        if tool.get("status") == "in_repair" or repair_days_overlapping(database, shop_id, tool["tool_id"], start, end):
            continue
        if overlap_taken_days(database, shop_id, tool["tool_id"], start, end, today=today):
            continue
        free.append(
            {
                "tool_id": tool["tool_id"],
                "number": tool.get("number"),
                "daily_price": money.fmt(tool.get("daily_price")),
                "deposit": money.fmt(tool.get("deposit")),
                "currency": tool.get("currency"),
                "repair_state": tool.get("repair_state"),
                "status": tool.get("status"),
                "photo_file_id": tool.get("photo_file_id"),
            }
        )
    return {"free_tools": free, "count": len(free), "from_date": start, "to_date": end}


@router.post("/api/bookings/{booking_id}/deposit")
def record_deposit(booking_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "bookings.manage")
    amount = security.money_field(payload.get("amount"), "amount")
    currency = _currency()
    today = clock.today()

    def write(t):
        booking = db.one(t, "bookings", {"shop_id": shop_id, "booking_id": booking_id})
        if booking is None:
            raise HTTPException(status_code=404, detail="booking not found")
        status = db.booking_effective_status(booking, today)
        if status != "booked":
            raise HTTPException(status_code=409, detail=f"this booking is {status} and cannot take a deposit")
        if booking.get("deposit_taken_amount") is not None:
            raise HTTPException(
                status_code=409,
                detail=f"the deposit of {money.fmt(booking.get('deposit_taken_amount'))} {currency} is already recorded as taken",
            )
        now = clock.now_utc()
        t.update(
            "bookings",
            {"deposit_taken_amount": amount, "deposit_taken_by": user.user_id, "deposit_taken_at": now, "updated_at": now},
            {"shop_id": shop_id, "booking_id": booking_id},
        )
        return now

    try:
        now = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another deposit was recorded at the same moment; the booking now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "deposit.taken",
        "booking",
        booking_id,
        {"amount": str(amount), "currency": currency},
    )
    return {
        "booking_id": booking_id,
        "deposit_taken_amount": money.fmt(amount),
        "deposit_taken_by": user.user_id,
        "deposit_taken_at": now,
        "currency": currency,
    }
