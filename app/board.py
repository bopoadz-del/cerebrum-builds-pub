"""Counter-board logic over the shop's own rows and app/clock.py.

Hand-outs due today with deposit, ID-photo and repair blockers, returns due
today, late hires with days and fee at each hire's own price, and the same
reason text the hand-out route refuses with.  The day is always shop-local
today from app/clock.py.
"""

from __future__ import annotations

from datetime import date

from app import clock, db as db_mod, money


def open_hires_for_tool(db, shop_id: str, tool_id: str) -> list[dict]:
    rows = db.read("hires", {"shop_id": shop_id, "tool_id": tool_id}, order="id")
    return [h for h in rows if h.get("status") in ("out", "awaiting_check")]


def open_repair_for_tool(db, shop_id: str, tool_id: str) -> dict | None:
    rows = db.read("repairs", {"shop_id": shop_id, "tool_id": tool_id}, order="id")
    opened = [r for r in rows if r.get("status") == "open"]
    return opened[-1] if opened else None


def customer_has_id_photo(db, shop_id: str, customer: dict | None) -> bool:
    if customer is None:
        return False
    if customer.get("current_id_photo_file_id"):
        return True
    return db.count("customer_photos", {"shop_id": shop_id, "customer_id": customer["customer_id"]}) > 0


def handout_blockers(db, shop_id: str, booking: dict, today: date | None = None) -> dict:
    """Whether this booking may be handed out now, and the reason when it may not."""
    day = today or clock.today()
    tool = db_mod.one(db, "tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]})
    customer = db_mod.one(db, "customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]})
    deposit_taken = booking.get("deposit_taken_amount") is not None and money.dec(booking.get("deposit_taken_amount")) > money.ZERO
    photo_on_file = customer_has_id_photo(db, shop_id, customer)
    tool_in_repair = bool(tool and (tool.get("status") == "in_repair" or open_repair_for_tool(db, shop_id, tool["tool_id"])))
    tool_retired = bool(tool and tool.get("status") == "retired")
    open_hire = open_hires_for_tool(db, shop_id, booking["tool_id"]) if tool else []
    status = db_mod.booking_effective_status(booking, day)
    customer_name = (customer or {}).get("name") or booking.get("customer_id") or "customer"
    tool_number = (tool or {}).get("number") or booking.get("tool_id") or "tool"

    reason: str | None = None
    if status == "cancelled":
        reason = "this booking was cancelled"
    elif status == "handed_out" or booking.get("hire_id"):
        reason = "this booking has already been handed out"
    elif status == "expired":
        reason = f"this booking expired on {booking.get('to_date')}"
    elif tool is None:
        reason = "the tool is no longer in this shop"
    elif not deposit_taken:
        reason = "the deposit has not been taken yet"
    elif not photo_on_file:
        reason = f"customer {customer_name} has no ID photo on file"
    elif tool_in_repair:
        reason = f"tool {tool_number} is in repair"
    elif tool_retired:
        reason = f"tool {tool_number} is retired"
    elif open_hire:
        reason = f"tool {tool_number} is still out on an open hire"

    return {
        "deposit_taken": deposit_taken,
        "id_photo_on_file": photo_on_file,
        "tool_in_repair": tool_in_repair,
        "tool_retired": tool_retired,
        "open_hire": bool(open_hire),
        "customer_name": customer_name,
        "tool_number": tool_number,
        "can_hand_out": reason is None,
        "block_reason": reason,
    }


def board_data(db, shop_id: str, today: date | None = None) -> dict:
    day = today or clock.today()
    database_rows_bookings = db.read("bookings", {"shop_id": shop_id}, order="id")
    hand_outs = []
    for booking in database_rows_bookings:
        status = db_mod.booking_effective_status(booking, day)
        if status != "booked":
            continue
        start = booking.get("from_date")
        end = booking.get("to_date")
        if start is None or end is None:
            continue
        if not (start <= day <= end):
            continue
        blockers = handout_blockers(db, shop_id, booking, day)
        hand_outs.append(
            {
                "booking_id": booking["booking_id"],
                "reference": booking.get("reference"),
                "customer_id": booking["customer_id"],
                "customer_name": blockers["customer_name"],
                "tool_id": booking["tool_id"],
                "tool_number": blockers["tool_number"],
                "from_date": start,
                "to_date": end,
                "deposit_taken": blockers["deposit_taken"],
                "deposit_taken_amount": money.fmt(booking.get("deposit_taken_amount")) if booking.get("deposit_taken_amount") is not None else None,
                "id_photo_on_file": blockers["id_photo_on_file"],
                "tool_in_repair": blockers["tool_in_repair"],
                "can_hand_out": blockers["can_hand_out"],
                "block_reason": blockers["block_reason"],
            }
        )

    hires = db.read("hires", {"shop_id": shop_id}, order="id")
    returns_due = []
    late_returns = []
    for hire in hires:
        status = hire.get("status")
        if status in ("closed", "closed_lost"):
            continue
        snapshot = db_mod.hire_snapshot(db, shop_id, hire["hire_id"])
        if snapshot is None:
            continue
        effective, figures = snapshot["effective"], snapshot["figures"]
        customer = db_mod.one(db, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
        tool = db_mod.one(db, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
        base = {
            "hire_id": hire["hire_id"],
            "reference": hire.get("reference"),
            "customer_id": hire["customer_id"],
            "customer_name": customer.get("name") or "",
            "tool_id": hire["tool_id"],
            "tool_number": tool.get("number") or "",
            "due_date": effective["due_date"],
            "daily_price": money.fmt(effective["daily_price"]),
        }
        if status == "out" and effective["due_date"] == day:
            returns_due.append(base)
        if figures["late_days"] > 0:
            late_returns.append(
                {
                    **base,
                    "status": status,
                    "late_days": figures["late_days"],
                    "late_fee_net": money.fmt(figures["late_fee_net"]),
                    "late_fee_vat": money.fmt(figures["late_fee_vat"]),
                    "late_fee_total": money.fmt(figures["late_fee_total"]),
                    "currency": hire.get("currency") or money.currency(),
                }
            )

    return {
        "date": day,
        "hand_outs_today": hand_outs,
        "returns_due_today": returns_due,
        "late_returns": late_returns,
        "counts": {
            "hand_outs_today": len(hand_outs),
            "returns_due_today": len(returns_due),
            "late_returns": len(late_returns),
        },
    }
