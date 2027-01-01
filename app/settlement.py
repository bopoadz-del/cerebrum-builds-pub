"""One settlement and recompute engine: late days at the booking's price, approved damage only, GST apart.

Every figure is recomputed from the latest corrected values by the same code: settle, a waiver, a damage decision,
an amendment and a closed-hire correction all come through here. Money is recorded, not moved.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Header

from . import audit, clock, events, money, store
from .errors import Conflict, Invalid, NotFound

router = APIRouter()

BLOCKING_CHARGE_STATES = ("pending_approval", "rejected", "reapproval_required")
CHARGED_STATES = ("approved", "charged")


def charges_of(database, shop_id: str, booking_id: str) -> list[dict]:
    return database.read("damage_charges", {"shop_id": shop_id, "booking_id": booking_id}, order="id")


def approved_total(charges: list[dict]):
    total = money.ZERO
    for charge in charges:
        if charge["state"] in CHARGED_STATES:
            cost = charge.get("approved_cost")
            if cost is None:
                cost = charge["cost"]
            total = total + money.as_decimal(cost)
    return money.quantize(total)


def compute_figures(booking: dict, charges: list[dict], deposit_taken) -> dict:
    """Every figure of a hire from the booking as it stands, its decided damage charges and the deposit taken."""
    from_date, to_date = booking["from_date"], booking["to_date"]
    days = (to_date - from_date).days + 1
    daily_price = money.as_decimal(booking["daily_price"])
    hire_charge = money.quantize(daily_price * days)
    hire_gst = money.gst_of(hire_charge)
    late_days = int(booking.get("late_days") or 0)
    late_fee = money.quantize(money.as_decimal(booking.get("late_fee_amount") or money.ZERO))
    late_charged = money.ZERO if booking.get("late_fee_state") == "waived" else late_fee
    late_gst = money.gst_of(late_charged)
    damage_total = approved_total(charges)
    damage_gst = money.gst_of(damage_total)
    total_gst = money.quantize(hire_gst + late_gst + damage_gst)
    taken = money.quantize(money.as_decimal(deposit_taken or money.ZERO))
    # GST is added on top of each charge and shown as its own line, held apart: it is never taken from the
    # deposit and never counted in the shortfall. Only the late days and the approved damage are measured
    # against the deposit.
    charges_total = money.quantize(late_charged + damage_total)
    applied = min(taken, charges_total)
    returned = money.quantize(taken - applied)
    shortfall = money.quantize(max(money.ZERO, charges_total - taken))
    return {
        "days": days,
        "hire_charge": hire_charge,
        "hire_gst": hire_gst,
        "late_days": late_days,
        "late_fee": late_fee,
        "late_fee_charged": late_charged,
        "late_fee_gst": late_gst,
        "damage_total": damage_total,
        "damage_gst": damage_gst,
        "total_gst": total_gst,
        "charges_total": charges_total,
        "deposit_taken": taken,
        "deposit_applied": applied,
        "deposit_returned": returned,
        "shortfall_owed": shortfall,
        "total_price": money.quantize(hire_charge + late_charged + damage_total + total_gst),
    }


def _deposit_row(database, shop_id: str, booking_id: str) -> dict | None:
    rows = database.read("deposits", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
    return rows[0] if rows else None


def figures_for(database, shop_id: str, booking: dict) -> dict:
    return compute_figures(booking, charges_of(database, shop_id, booking["booking_id"]),
                           (_deposit_row(database, shop_id, booking["booking_id"]) or {}).get("amount"))


def refresh_open_booking(database, shop_id: str, booking: dict) -> dict:
    """Keep the figures of an open hire in step with its latest values (no settlement yet)."""
    figures = figures_for(database, shop_id, booking)
    values = {
        "hire_charge": figures["hire_charge"],
        "hire_gst": figures["hire_gst"],
        "late_fee_gst": figures["late_fee_gst"],
        "damage_total": figures["damage_total"],
        "damage_gst": figures["damage_gst"],
        "total_gst": figures["total_gst"],
        "deposit_applied": figures["deposit_applied"],
        "shortfall_owed": figures["shortfall_owed"],
        "updated_at": clock.now(),
    }
    database.update("bookings", values, {"shop_id": shop_id, "booking_id": booking["booking_id"]})
    return figures


def recompute_settlement(database, shop_id: str, booking: dict) -> dict:
    """A closed hire's figures carried into its settlement from the latest corrected values."""
    booking_id = booking["booking_id"]
    rows = database.read("settlements", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
    if not rows:
        raise Conflict("this hire has no settlement yet")
    settlement = rows[0]
    figures = figures_for(database, shop_id, booking)
    shortfall_state = booking.get("shortfall_state") or "none"
    if figures["shortfall_owed"] > 0:
        if shortfall_state not in ("paid", "written_off"):
            shortfall_state = "owed"
    else:
        shortfall_state = "none"
    now = clock.now()
    database.update("settlements", {
        "hire_charge": figures["hire_charge"],
        "hire_gst": figures["hire_gst"],
        "late_fee": figures["late_fee_charged"],
        "late_fee_gst": figures["late_fee_gst"],
        "damage_total": figures["damage_total"],
        "damage_gst": figures["damage_gst"],
        "total_gst": figures["total_gst"],
        "deposit_taken": figures["deposit_taken"],
        "deposit_applied": figures["deposit_applied"],
        "deposit_returned": figures["deposit_returned"],
        "shortfall_owed": figures["shortfall_owed"],
        "shortfall_state": shortfall_state,
        "updated_at": now,
    }, {"shop_id": shop_id, "booking_id": booking_id})
    database.update("bookings", {
        "hire_charge": figures["hire_charge"],
        "hire_gst": figures["hire_gst"],
        "late_fee_gst": figures["late_fee_gst"],
        "damage_total": figures["damage_total"],
        "damage_gst": figures["damage_gst"],
        "total_gst": figures["total_gst"],
        "deposit_applied": figures["deposit_applied"],
        "deposit_returned": figures["deposit_returned"],
        "shortfall_owed": figures["shortfall_owed"],
        "shortfall_state": shortfall_state,
        "updated_at": now,
    }, {"shop_id": shop_id, "booking_id": booking_id})
    shortfalls = database.read("shortfalls", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
    if shortfalls:
        if figures["shortfall_owed"] > 0:
            database.update("shortfalls", {"amount": figures["shortfall_owed"], "state": shortfall_state},
                            {"shop_id": shop_id, "booking_id": booking_id})
        else:
            database.update("shortfalls", {"amount": money.ZERO, "state": "none"},
                            {"shop_id": shop_id, "booking_id": booking_id})
    elif figures["shortfall_owed"] > 0:
        database.insert("shortfalls", {
            "shortfall_id": uuid.uuid4().hex, "shop_id": shop_id, "booking_id": booking_id,
            "customer_id": booking["customer_id"], "amount": figures["shortfall_owed"],
            "state": shortfall_state, "recorded_by": None, "recorded_at": None,
        })
    return figures


def settle(caller, booking_id: str) -> dict:
    shop_id = caller.shop_id
    settlement_id = uuid.uuid4().hex
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] == "closed":
            raise Conflict("this hire is already settled and closed; a second settlement is refused")
        if booking["state"] != "returned":
            raise Conflict(f"the deposit is settled only after the tool is back: this hire is {booking['state']}")
        existing = t.read("settlements", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if existing:
            raise Conflict("this hire already has a settlement")
        deposit = _deposit_row(t, shop_id, booking_id)
        if not deposit or deposit["state"] != "held":
            raise Conflict("no deposit is held on this booking, so there is nothing to settle")
        charges = charges_of(t, shop_id, booking_id)
        undecided = [c for c in charges if c["state"] in BLOCKING_CHARGE_STATES]
        if undecided:
            names = ", ".join(f"{c['damage_charge_id']} ({c['state']})" for c in undecided)
            raise Conflict(f"every damage charge on this hire must be decided before settlement: waiting on {names}")
        figures = compute_figures(booking, charges, deposit["amount"])
        shortfall_state = "owed" if figures["shortfall_owed"] > 0 else "none"
        t.insert("settlements", {
            "settlement_id": settlement_id,
            "shop_id": shop_id,
            "booking_id": booking_id,
            "hire_charge": figures["hire_charge"],
            "hire_gst": figures["hire_gst"],
            "late_fee": figures["late_fee_charged"],
            "late_fee_gst": figures["late_fee_gst"],
            "damage_total": figures["damage_total"],
            "damage_gst": figures["damage_gst"],
            "total_gst": figures["total_gst"],
            "deposit_taken": figures["deposit_taken"],
            "deposit_applied": figures["deposit_applied"],
            "deposit_returned": figures["deposit_returned"],
            "shortfall_owed": figures["shortfall_owed"],
            "shortfall_state": shortfall_state,
            "created_by": caller.user_id,
            "created_at": now,
            "updated_at": now,
        })
        late_fee_state = booking.get("late_fee_state")
        if late_fee_state == "assessed":
            late_fee_state = "settled"
        t.update("bookings", {
            "state": "closed",
            "deposit_state": "settled",
            "late_fee_state": late_fee_state,
            "damage_total": figures["damage_total"],
            "deposit_applied": figures["deposit_applied"],
            "deposit_returned": figures["deposit_returned"],
            "shortfall_owed": figures["shortfall_owed"],
            "shortfall_state": shortfall_state,
            "hire_gst": figures["hire_gst"],
            "late_fee_gst": figures["late_fee_gst"],
            "damage_gst": figures["damage_gst"],
            "total_gst": figures["total_gst"],
            "closed_at": now,
            "closed_by": caller.user_id,
            "updated_at": now,
        }, {"shop_id": shop_id, "booking_id": booking_id})
        t.update("deposits", {"state": "settled"}, {"shop_id": shop_id, "booking_id": booking_id})
        fee_rows = t.read("late_fees", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if fee_rows and fee_rows[0]["state"] == "assessed":
            t.update("late_fees", {"state": "settled"}, {"shop_id": shop_id, "booking_id": booking_id})
        for charge in charges:
            if charge["state"] == "approved":
                t.update("damage_charges", {"state": "charged", "updated_at": now},
                         {"shop_id": shop_id, "damage_charge_id": charge["damage_charge_id"]})
        if figures["shortfall_owed"] > 0:
            t.insert("shortfalls", {
                "shortfall_id": uuid.uuid4().hex, "shop_id": shop_id, "booking_id": booking_id,
                "customer_id": booking["customer_id"], "amount": figures["shortfall_owed"],
                "state": "owed", "reason": None, "recorded_by": None, "recorded_at": None,
            })
    booking = store.get().read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
    tool = store.get().read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
    booking = dict(booking)
    booking["_tool_number"] = tool[0]["number"] if tool else booking["tool_id"]
    from . import documents
    document = documents.issue(shop_id, booking, "return_receipt", caller.user_id)
    audit.record(shop_id, caller.user_id, "settlement.made", resource_type="booking", resource_id=booking_id,
                 details={"settlement_id": settlement_id, "deposit_applied": money.text(figures["deposit_applied"]),
                          "deposit_returned": money.text(figures["deposit_returned"]),
                          "shortfall_owed": money.text(figures["shortfall_owed"])})
    customer = store.get().read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
    if customer and tool:
        events.tool_returned_settled(shop_id, booking, customer[0]["name"], tool[0]["number"], {
            "charges": money.text(figures["charges_total"]), "total_gst": money.text(figures["total_gst"]),
            "deposit_returned": money.text(figures["deposit_returned"]),
            "shortfall_owed": money.text(figures["shortfall_owed"]),
        })
        if figures["shortfall_owed"] > 0:
            events.shortfall_recorded(shop_id, booking, customer[0]["name"], tool[0]["number"],
                                      money.text(figures["shortfall_owed"]))
    return {
        "booking_id": booking_id,
        "state": "closed",
        "settlement_id": settlement_id,
        "hire_charge": money.text(figures["hire_charge"]),
        "hire_gst": money.text(figures["hire_gst"]),
        "late_fee": money.text(figures["late_fee_charged"]),
        "late_fee_gst": money.text(figures["late_fee_gst"]),
        "damage_total": money.text(figures["damage_total"]),
        "damage_gst": money.text(figures["damage_gst"]),
        "total_gst": money.text(figures["total_gst"]),
        "deposit_taken": money.text(figures["deposit_taken"]),
        "deposit_applied": money.text(figures["deposit_applied"]),
        "deposit_returned": money.text(figures["deposit_returned"]),
        "shortfall_owed": money.text(figures["shortfall_owed"]),
        "shortfall_state": "owed" if figures["shortfall_owed"] > 0 else "none",
        "receipt_document_id": document["document_id"],
    }


def record_shortfall(caller, booking_id: str, data: dict) -> dict:
    from . import validators
    action = validators.req_choice(data, "action", ("paid", "written_off"))
    reason = validators.req_text(data, "reason", max_len=500)
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] != "closed":
            raise Conflict("a shortfall is recorded on a closed hire")
        if (booking.get("shortfall_state") or "none") != "owed":
            raise Conflict("there is no shortfall owed on this hire, or it was already cleared")
        t.update("bookings", {"shortfall_state": action, "updated_at": now},
                 {"shop_id": shop_id, "booking_id": booking_id})
        t.update("shortfalls", {"state": action, "reason": reason, "recorded_by": caller.user_id, "recorded_at": now},
                 {"shop_id": shop_id, "booking_id": booking_id})
        t.update("settlements", {"shortfall_state": action, "updated_at": now},
                 {"shop_id": shop_id, "booking_id": booking_id})
        owed = booking.get("shortfall_owed")
    audit.record(shop_id, caller.user_id, "shortfall.recorded", resource_type="booking", resource_id=booking_id,
                 details={"action": action, "reason": reason, "amount": money.text(owed)})
    return {
        "booking_id": booking_id,
        "shortfall_owed": money.text(owed),
        "shortfall_state": action,
        "recorded_by": caller.user_id,
        "recorded_at": now.isoformat(),
    }


@router.post("/api/bookings/{booking_id}/settle")
async def post_settle(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    caller.require("settlement.manage", "only counter staff or the manager settle a deposit")
    return settle(caller, booking_id)


@router.post("/api/bookings/{booking_id}/shortfall")
async def post_shortfall(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    from . import deps, validators
    caller = deps.caller_from_header(authorization)
    caller.require("pricing.manage", "only the shop manager records a shortfall as paid or written off")
    return record_shortfall(caller, booking_id, validators.as_object(body))
