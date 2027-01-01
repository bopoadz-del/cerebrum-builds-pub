"""The working view for today in the shop's time zone: hand outs due, returns due, decisions waiting, what is late."""

from __future__ import annotations

from fastapi import APIRouter, Header

from . import booking_rules, clock, store, settlement
from .errors import NotFound

router = APIRouter()


def _names(shop_id: str) -> tuple[dict, dict]:
    database = store.get()
    customers = {row["customer_id"]: row["name"] for row in database.read("customers", {"shop_id": shop_id})}
    tools = {row["tool_id"]: row["number"] for row in database.read("tools", {"shop_id": shop_id})}
    return customers, tools


def _item(booking: dict, customers: dict, tools: dict) -> dict:
    return {
        "booking_id": booking["booking_id"],
        "customer_id": booking["customer_id"],
        "customer_name": customers.get(booking["customer_id"]),
        "tool_id": booking["tool_id"],
        "tool_number": tools.get(booking["tool_id"]),
        "from_date": booking["from_date"].isoformat(),
        "to_date": booking["to_date"].isoformat(),
        "state": booking["state"],
    }


def today_view(shop_id: str) -> dict:
    database = store.get()
    today = clock.today()
    bookings = database.read("bookings", {"shop_id": shop_id}, order="id")
    customers, tools = _names(shop_id)
    handouts_due, returns_due, waiting, late = [], [], [], []
    for booking in bookings:
        item = _item(booking, customers, tools)
        if booking["state"] == "booked" and booking["from_date"] <= today:
            item["due_on"] = booking["from_date"].isoformat()
            handouts_due.append(item)
        if booking["state"] == "handed_out":
            if booking["to_date"] == today:
                returns_due.append(item)
            if booking["to_date"] < today:
                late_item = dict(item)
                late_item["booked_to"] = booking["to_date"].isoformat()
                late_item["days_late"] = (today - booking["to_date"]).days
                late.append(late_item)
        if booking["state"] in ("returned", "closed"):
            charges = settlement.charges_of(database, shop_id, booking["booking_id"])
            undecided = [c for c in charges if c["state"] in settlement.BLOCKING_CHARGE_STATES]
            if undecided:
                waiting_item = dict(item)
                waiting_item["waiting_on"] = len(undecided)
                waiting_item["charge_states"] = sorted({c["state"] for c in undecided})
                waiting.append(waiting_item)
    return {
        "handouts_due": handouts_due,
        "returns_due": returns_due,
        "waiting_decisions": waiting,
        "late_hires": late,
        "today": today.isoformat(),
        "timezone": clock.timezone_name(),
    }


@router.get("/api/operations/today")
async def get_today(authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    caller.require("bookings.read")
    view = today_view(caller.shop_id)
    return {
        "handouts_due": view["handouts_due"],
        "returns_due": view["returns_due"],
        "waiting_decisions": view["waiting_decisions"],
        "late_hires": view["late_hires"],
        "today": view["today"],
        "timezone": view["timezone"],
    }
