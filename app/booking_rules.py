"""Booking, amend, cancel and free-tool rules over booking_days, each check and its write in one transaction.

A tool has one booking for any day: the day rows sit under a unique (shop, tool, day) index, so two counters pressing
at the same moment cannot both get the day - the second is told how the tool stands now.
"""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Header, Request

from . import audit, clock, events, money, store
from .errors import AppError, Conflict, Invalid, NotFound

router = APIRouter()

ACTIVE_BOOKING_STATES = ("booked", "handed_out", "returned")


def get_booking(shop_id: str, booking_id: str) -> dict:
    rows = store.get().read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
    if not rows:
        raise NotFound("there is no such booking in this shop")
    return rows[0]


def get_tool(shop_id: str, tool_id: str) -> dict:
    rows = store.get().read("tools", {"shop_id": shop_id, "tool_id": tool_id}, limit=1)
    if not rows:
        raise NotFound("there is no such tool in this shop")
    return rows[0]


def get_customer(shop_id: str, customer_id: str) -> dict:
    rows = store.get().read("customers", {"shop_id": shop_id, "customer_id": customer_id}, limit=1)
    if not rows:
        raise NotFound("there is no such customer in this shop")
    return rows[0]


def days_between(from_date: date, to_date: date) -> list[date]:
    return [date.fromordinal(n) for n in range(from_date.toordinal(), to_date.toordinal() + 1)]


def hire_charge_for(daily_price, from_date: date, to_date: date):
    days = (to_date - from_date).days + 1
    return money.quantize(money.as_decimal(daily_price) * days)


def _day_text(days: list[date]) -> str:
    return ", ".join(day.isoformat() for day in days)


def clashing_days(shop_id: str, tool_id: str, days: list[date], exclude_booking_id: str | None = None,
                  database=None) -> list[date]:
    database = database or store.get()
    rows = database.read("booking_days", {"shop_id": shop_id, "tool_id": tool_id, "day": {"in": days}})
    taken = sorted({row["day"] for row in rows if row["booking_id"] != exclude_booking_id})
    return taken


def _refuse_tool_unusable(tool: dict, *, for_handout: bool = False) -> None:
    state = tool["state"]
    number = tool.get("number") or tool["tool_id"]
    if state == "in_repair" or tool.get("open_repair_id"):
        raise Conflict(f"tool {number} is in repair (repair {tool.get('open_repair_id')}) and cannot be booked or handed out")
    if state == "out_of_use":
        raise Conflict(f"tool {number} is out of use and cannot be booked or handed out")
    if state == "removed":
        raise Conflict(f"tool {number} was removed and cannot be booked or handed out")
    if for_handout and state == "on_hire":
        raise Conflict(f"tool {number} is already on hire")


def free_tools(shop_id: str, from_date: date, to_date: date) -> list[dict]:
    """Only tools free on every day of the range and not in repair, out of use or removed."""
    days = days_between(from_date, to_date)
    database = store.get()
    tools = database.read("tools", {"shop_id": shop_id}, order="number")
    taken_rows = database.read("booking_days", {"shop_id": shop_id, "day": {"in": days}})
    taken = {row["tool_id"] for row in taken_rows}
    out = []
    for tool in tools:
        if tool["state"] in ("in_repair", "out_of_use", "removed"):
            continue
        if tool["tool_id"] in taken or tool.get("open_repair_id"):
            continue
        out.append({
            "tool_id": tool["tool_id"],
            "number": tool["number"],
            "daily_price": money.text(tool["daily_price"]),
            "deposit": money.text(tool["deposit"]),
            "photo_file_id": tool.get("photo_file_id"),
            "state": tool["state"],
        })
    return out


def create_booking(caller, data: dict) -> dict:
    from . import validators
    tool_id = validators.req_id(data, "tool_id")
    customer_id = validators.req_id(data, "customer_id")
    from_date = validators.req_date(data, "from_date")
    to_date = validators.req_date(data, "to_date")
    days = validators.day_range(from_date, to_date)
    database = store.get()
    tool = get_tool(caller.shop_id, tool_id)
    customer = get_customer(caller.shop_id, customer_id)
    if customer["state"] == "removed":
        raise Conflict("that customer was removed and cannot be booked")
    _refuse_tool_unusable(tool)
    if not tool.get("number") or tool.get("daily_price") is None or tool.get("deposit") is None:
        raise Conflict("the tool has no number, daily price and deposit set yet")
    daily_price = money.as_decimal(tool["daily_price"])
    deposit = money.as_decimal(tool["deposit"])
    charge = money.quantize(daily_price * len(days))
    booking_id = uuid.uuid4().hex
    now = clock.now()
    try:
        with store.transaction() as t:
            fresh_tool = t.read("tools", {"shop_id": caller.shop_id, "tool_id": tool_id}, limit=1)
            if not fresh_tool:
                raise NotFound("there is no such tool in this shop")
            fresh_tool = fresh_tool[0]
            _refuse_tool_unusable(fresh_tool)
            fresh_customer = t.read("customers", {"shop_id": caller.shop_id, "customer_id": customer_id}, limit=1)
            if not fresh_customer:
                raise NotFound("there is no such customer in this shop")
            if fresh_customer[0]["state"] == "removed":
                raise Conflict("that customer was removed and cannot be booked")
            clashes = clashing_days(caller.shop_id, tool_id, days, database=t)
            if clashes:
                raise Conflict(f"tool {fresh_tool['number']} is already booked on these days: {_day_text(clashes)}")
            row = {
                "booking_id": booking_id,
                "shop_id": caller.shop_id,
                "tool_id": tool_id,
                "customer_id": customer_id,
                "from_date": from_date,
                "to_date": to_date,
                "daily_price": daily_price,
                "deposit": deposit,
                "hire_charge": charge,
                "state": "booked",
                "deposit_state": "pending",
                "late_days": 0,
                "late_fee_amount": money.ZERO,
                "late_fee_state": "none",
                "damage_total": money.ZERO,
                "deposit_applied": money.ZERO,
                "deposit_returned": money.ZERO,
                "shortfall_owed": money.ZERO,
                "shortfall_state": "none",
                "hire_gst": money.gst_of(charge),
                "late_fee_gst": money.ZERO,
                "damage_gst": money.ZERO,
                "total_gst": money.gst_of(charge),
                "created_at": now,
                "created_by": caller.user_id,
                "updated_at": now,
            }
            t.insert("bookings", row)
            t.insert_many("booking_days", [{
                "shop_id": caller.shop_id, "tool_id": tool_id, "booking_id": booking_id, "day": day,
            } for day in days])
    except store.TryAgain:
        raise Conflict("another booking was made for this tool at the same moment; look at the booking list and try again") from None
    except store.Refused as exc:
        raise Conflict(f"the booking was refused: {exc}") from None
    audit.record(caller.shop_id, caller.user_id, "booking.created", resource_type="booking", resource_id=booking_id,
                 details={"tool_id": tool_id, "customer_id": customer_id, "from_date": from_date.isoformat(),
                          "to_date": to_date.isoformat(), "daily_price": money.text(daily_price), "deposit": money.text(deposit)})
    events.booking_made(caller.shop_id, {"customer_id": customer_id, "from_date": from_date.isoformat(),
                                         "to_date": to_date.isoformat(), "deposit": money.text(deposit)},
                        customer["name"], tool["number"])
    return {
        "booking_id": booking_id,
        "tool_id": tool_id,
        "customer_id": customer_id,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "daily_price": money.text(daily_price),
        "deposit": money.text(deposit),
        "hire_charge": money.text(charge),
        "state": "booked",
    }


def cancel_booking(caller, booking_id: str) -> dict:
    database = store.get()
    now = clock.now()
    released: list[date] = []
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": caller.shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] != "booked":
            raise Conflict(f"a booking that is {booking['state']} cannot be called off")
        day_rows = t.read("booking_days", {"shop_id": caller.shop_id, "booking_id": booking_id})
        released = sorted(row["day"] for row in day_rows)
        t.delete("booking_days", {"shop_id": caller.shop_id, "booking_id": booking_id})
        deposit_state = "cancelled"
        if booking["deposit_state"] == "held":
            deposit_state = "refunded"
            t.update("deposits", {"state": "refunded", "refunded_at": now},
                     {"shop_id": caller.shop_id, "booking_id": booking_id})
        t.update("bookings", {
            "state": "cancelled", "deposit_state": deposit_state,
            "cancelled_at": now, "cancelled_by": caller.user_id, "updated_at": now,
        }, {"shop_id": caller.shop_id, "booking_id": booking_id})
    audit.record(caller.shop_id, caller.user_id, "booking.cancelled", resource_type="booking", resource_id=booking_id,
                 details={"released_days": [d.isoformat() for d in released], "deposit_state": deposit_state})
    from . import documents
    documents.mark_agreement_cancelled(caller.shop_id, booking_id)
    customer = store.get().read("customers", {"shop_id": caller.shop_id, "customer_id": booking["customer_id"]}, limit=1)
    tool = store.get().read("tools", {"shop_id": caller.shop_id, "tool_id": booking["tool_id"]}, limit=1)
    if customer and tool:
        events.booking_cancelled(caller.shop_id, {
            "customer_id": booking["customer_id"], "from_date": booking["from_date"].isoformat(),
            "to_date": booking["to_date"].isoformat()}, customer[0]["name"], tool[0]["number"], deposit_state)
    return {
        "booking_id": booking_id,
        "state": "cancelled",
        "deposit_state": deposit_state,
        "released_days": [d.isoformat() for d in released],
    }


@router.get("/api/tools/free")
async def get_free_tools(request: Request, from_date: str | None = None, to_date: str | None = None,
                         authorization: str | None = Header(default=None)):
    from . import deps, validators
    caller = deps.caller_from_header(authorization)
    caller.require("bookings.read")
    if from_date is None or to_date is None:
        body = await _json_body(request)
        if from_date is None:
            from_date = body.get("from_date")
        if to_date is None:
            to_date = body.get("to_date")
    start = clock.parse_day(from_date, "from_date") if from_date is not None else None
    end = clock.parse_day(to_date, "to_date") if to_date is not None else None
    if start is None:
        raise Invalid("from_date is required", field="from_date")
    if end is None:
        raise Invalid("to_date is required", field="to_date")
    validators.day_range(start, end)
    return {"tools": free_tools(caller.shop_id, start, end)}


async def _json_body(request) -> dict:
    """The fields of a GET that sent them in a JSON body rather than the query."""
    try:
        got = await request.json()
    except Exception:  # noqa: BLE001 - no body, or not JSON: the query stands
        return {}
    return got if isinstance(got, dict) else {}
