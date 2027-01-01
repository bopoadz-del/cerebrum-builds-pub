"""Bookings and hires: book, take the deposit, hand out, cancel, take back, waive a late fee, read a hire.

Every state and role rule is checked before one transaction writes the change.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Form, Header, UploadFile

from . import audit, booking_rules, clock, documents, events, files, money, settlement, store, validators
from .errors import Conflict, Forbidden, Invalid, NotFound

router = APIRouter()


def booking_reply(shop_id: str, booking: dict) -> dict:
    database = store.get()
    customer = database.read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
    tool = database.read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
    return {
        "booking_id": booking["booking_id"],
        "customer_id": booking["customer_id"],
        "customer_name": customer[0]["name"] if customer else None,
        "tool_id": booking["tool_id"],
        "tool_number": tool[0]["number"] if tool else None,
        "from_date": booking["from_date"].isoformat(),
        "to_date": booking["to_date"].isoformat(),
        "daily_price": money.text(booking["daily_price"]),
        "deposit": money.text(booking["deposit"]),
        "hire_charge": money.text(booking["hire_charge"]),
        "state": booking["state"],
        "deposit_state": booking["deposit_state"],
        "handed_out_at": clock.local_iso(booking.get("handed_out_at")),
        "hand_out_condition": booking.get("hand_out_condition"),
        "hand_out_photo_ids": list(booking.get("hand_out_photo_ids") or []),
        "returned_on": booking["returned_on"].isoformat() if booking.get("returned_on") else None,
        "return_condition": booking.get("return_condition"),
        "return_photo_ids": list(booking.get("return_photo_ids") or []),
        "late_days": int(booking.get("late_days") or 0),
        "late_fee_amount": money.text(booking.get("late_fee_amount") or 0),
        "late_fee_state": booking.get("late_fee_state") or "none",
        "waiver_reason": booking.get("waiver_reason"),
        "waived_by": booking.get("waived_by"),
        "waived_at": clock.local_iso(booking.get("waived_at")),
        "damage_total": money.text(booking.get("damage_total") or 0),
        "deposit_applied": money.text(booking.get("deposit_applied") or 0),
        "deposit_returned": money.text(booking.get("deposit_returned") or 0),
        "shortfall_owed": money.text(booking.get("shortfall_owed") or 0),
        "shortfall_state": booking.get("shortfall_state") or "none",
        "hire_gst": money.text(booking.get("hire_gst") or 0),
        "late_fee_gst": money.text(booking.get("late_fee_gst") or 0),
        "damage_gst": money.text(booking.get("damage_gst") or 0),
        "total_gst": money.text(booking.get("total_gst") or 0),
        "agreement_document_id": booking.get("agreement_document_id"),
        "receipt_document_id": booking.get("receipt_document_id"),
    }


def _caller(authorization: str | None):
    from . import deps
    return deps.caller_from_header(authorization)


@router.get("/api/bookings")
async def list_bookings(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("bookings.read")
    rows = store.get().read("bookings", {"shop_id": caller.shop_id}, order="-id")
    return {"bookings": [booking_reply(caller.shop_id, row) for row in rows]}


@router.post("/api/bookings")
async def post_booking(body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("bookings.write", "only counter staff or the manager makes a booking")
    return booking_rules.create_booking(caller, validators.as_object(body))


@router.get("/api/bookings/{booking_id}")
async def get_booking(booking_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("bookings.read")
    booking = booking_rules.get_booking(caller.shop_id, booking_id)
    return booking_reply(caller.shop_id, booking)


@router.post("/api/bookings/{booking_id}/deposit")
async def post_deposit(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("deposits.take", "only counter staff or the manager takes a deposit")
    data = validators.as_object(body)
    amount = validators.req_money(data, "amount")
    shop_id = caller.shop_id
    now = clock.now()
    deposit_id = uuid.uuid4().hex
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] in ("cancelled", "closed"):
            raise Conflict(f"this booking is {booking['state']}; no deposit is taken on it")
        if booking["deposit_state"] != "pending":
            raise Conflict(f"the deposit on this booking is already {booking['deposit_state']}; it is taken once")
        expected = money.as_decimal(booking["deposit"])
        if amount != expected:
            raise Invalid(f"amount must be the deposit of this booking: {money.text(expected)}", field="amount")
        t.insert("deposits", {
            "deposit_id": deposit_id, "shop_id": shop_id, "booking_id": booking_id, "amount": amount,
            "state": "held", "taken_by": caller.user_id, "taken_at": now, "refunded_at": None,
        })
        t.update("bookings", {"deposit_state": "held", "updated_at": now},
                 {"shop_id": shop_id, "booking_id": booking_id})
    audit.record(shop_id, caller.user_id, "deposit.taken", resource_type="booking", resource_id=booking_id,
                 details={"deposit_id": deposit_id, "amount": money.text(amount)})
    return {"deposit_id": deposit_id, "booking_id": booking_id, "amount": money.text(amount), "state": "held"}


@router.post("/api/bookings/{booking_id}/hand-out")
async def post_hand_out(booking_id: str, condition: str | None = Form(None), photo: UploadFile | None = File(None),
                        authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("handout.manage", "only counter staff or the manager hands a tool out")
    shop_id = caller.shop_id
    condition_text = validators.req_text({"condition": condition}, "condition", max_len=2000)
    if photo is None or not getattr(photo, "filename", None):
        raise Invalid("photo is required", field="photo")
    raw = photo.file.read()
    if not raw:
        raise Invalid("photo is required", field="photo")
    booking = booking_rules.get_booking(shop_id, booking_id)
    _check_hand_out(booking, shop_id, store.get())
    stored = files.store_bytes(shop_id, "booking_hand_out", booking_id, photo.filename, raw, caller.user_id)
    now = clock.now()
    with store.transaction() as t:
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not fresh:
            raise NotFound("there is no such booking in this shop")
        booking = fresh[0]
        tool = _check_hand_out(booking, shop_id, t)
        deposit = t.read("deposits", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not deposit:
            raise Conflict("the deposit for this booking has not been taken: take the deposit before handing the tool out")
        t.update("bookings", {
            "state": "handed_out",
            "handed_out_at": now,
            "handed_out_by": caller.user_id,
            "hand_out_condition": condition_text,
            "hand_out_photo_ids": [stored["file_id"]],
            "updated_at": now,
        }, {"shop_id": shop_id, "booking_id": booking_id})
        t.update("tools", {"state": "on_hire", "updated_at": now},
                 {"shop_id": shop_id, "tool_id": booking["tool_id"]})
    fresh = booking_rules.get_booking(shop_id, booking_id)
    doc = documents.issue(shop_id, dict(fresh, _tool_number=tool["number"]), "agreement", caller.user_id)
    audit.record(shop_id, caller.user_id, "handout.made", resource_type="booking", resource_id=booking_id,
                 details={"tool_id": booking["tool_id"], "agreement_document_id": doc["document_id"],
                          "photo_file_id": stored["file_id"]})
    customer = store.get().read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
    if customer:
        events.tool_handed_out(shop_id, booking, customer[0]["name"], tool["number"], booking["to_date"])
    return {
        "booking_id": booking_id,
        "deposit_id": deposit[0]["deposit_id"],
        "agreement_document_id": doc["document_id"],
        "state": "handed_out",
        "tool_state": "on_hire",
        "handed_out_at": now.isoformat(),
    }


def _check_hand_out(booking: dict, shop_id: str, database) -> dict:
    """Every refusal that holds at hand out, said in words the counter can act on."""
    if booking["state"] == "handed_out":
        raise Conflict("this booking has already been handed out")
    if booking["state"] in ("returned", "closed"):
        raise Conflict(f"this booking is {booking['state']} and nothing is handed out on it again")
    if booking["state"] == "cancelled":
        raise Conflict("this booking was called off")
    if booking["deposit_state"] != "held":
        raise Conflict("the deposit for this booking has not been taken: take the deposit before handing the tool out")
    customer = database.read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
    if not customer:
        raise NotFound("the customer of this booking is gone")
    if customer[0]["state"] == "removed":
        raise Conflict("this customer was removed and no tool is handed out to them")
    if not customer[0].get("id_photo_file_id"):
        raise Conflict("the customer's ID photo is not on file: add the ID photo before handing the tool out")
    tool = database.read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
    if not tool:
        raise NotFound("the tool of this booking is gone")
    tool = tool[0]
    if tool["state"] == "in_repair" or tool.get("open_repair_id"):
        raise Conflict(f"tool {tool['number']} is in repair (repair {tool.get('open_repair_id')}) and cannot be handed out")
    if tool["state"] == "out_of_use":
        raise Conflict(f"tool {tool['number']} is out of use and cannot be handed out")
    if tool["state"] == "removed":
        raise Conflict(f"tool {tool['number']} was removed and cannot be handed out")
    if tool["state"] == "on_hire":
        raise Conflict(f"tool {tool['number']} is already on hire")
    return tool


@router.post("/api/bookings/{booking_id}/cancel")
async def post_cancel(booking_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("bookings.write", "only counter staff or the manager calls a booking off")
    return booking_rules.cancel_booking(caller, booking_id)


@router.post("/api/bookings/{booking_id}/return")
async def post_return(booking_id: str, returned_on: str | None = Form(None), condition: str | None = Form(None),
                      photo: UploadFile | None = File(None), authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("return.manage", "only counter staff or the manager takes a tool back")
    shop_id = caller.shop_id
    day = clock.parse_day(validators.req_text({"returned_on": returned_on}, "returned_on", max_len=40), "returned_on")
    condition_text = validators.req_text({"condition": condition}, "condition", max_len=2000)
    if photo is None or not getattr(photo, "filename", None):
        raise Invalid("photo is required", field="photo")
    raw = photo.file.read()
    if not raw:
        raise Invalid("photo is required", field="photo")
    booking = booking_rules.get_booking(shop_id, booking_id)
    if booking["state"] != "handed_out":
        raise Conflict(f"only a tool that is out on hire comes back: this hire is {booking['state']}")
    hand_out_day = clock.day_of(booking["handed_out_at"].isoformat() if booking.get("handed_out_at") else None)
    today = clock.today()
    if day > today:
        raise Invalid("returned_on cannot be in the future: the tool has not come back yet", field="returned_on")
    if hand_out_day and day < hand_out_day:
        raise Invalid("returned_on cannot be before the day the tool was handed out", field="returned_on")
    stored = files.store_bytes(shop_id, "booking_return", booking_id, photo.filename, raw, caller.user_id)
    now = clock.now()
    late_days = max(0, (day - booking["to_date"]).days)
    daily_price = money.as_decimal(booking["daily_price"])
    late_fee = money.quantize(daily_price * late_days)
    return_id = uuid.uuid4().hex
    late_fee_id = None
    with store.transaction() as t:
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not fresh or fresh[0]["state"] != "handed_out":
            raise Conflict("this hire changed while the tool was being taken back; look at it again")
        booking = fresh[0]
        t.insert("returns", {
            "return_id": return_id, "shop_id": shop_id, "booking_id": booking_id, "returned_on": day,
            "condition": condition_text, "photo_ids": [stored["file_id"]], "recorded_by": caller.user_id,
            "recorded_at": now,
        })
        values = {
            "state": "returned", "returned_on": day, "return_condition": condition_text,
            "return_photo_ids": [stored["file_id"]], "returned_recorded_by": caller.user_id,
            "returned_recorded_at": now, "late_days": late_days, "late_fee_amount": late_fee,
            "late_fee_state": "assessed" if late_days > 0 else "none", "updated_at": now,
        }
        t.update("bookings", values, {"shop_id": shop_id, "booking_id": booking_id})
        if late_days > 0:
            late_fee_id = uuid.uuid4().hex
            t.insert("late_fees", {
                "late_fee_id": late_fee_id, "shop_id": shop_id, "booking_id": booking_id, "late_days": late_days,
                "daily_price": daily_price, "amount": late_fee, "state": "assessed", "created_at": now,
            })
        tool_rows = t.read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
        if tool_rows:
            tool_state = "available" if tool_rows[0]["state"] == "on_hire" else tool_rows[0]["state"]
            t.update("tools", {"state": tool_state, "updated_at": now},
                     {"shop_id": shop_id, "tool_id": booking["tool_id"]})
        else:
            tool_state = "available"
        fresh_booking = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
        settlement.refresh_open_booking(t, shop_id, fresh_booking)
    audit.record(shop_id, caller.user_id, "return.recorded", resource_type="booking", resource_id=booking_id,
                 details={"returned_on": day.isoformat(), "late_days": late_days, "late_fee_amount": money.text(late_fee)})
    return {
        "return_id": return_id,
        "booking_id": booking_id,
        "returned_on": day.isoformat(),
        "late_days": late_days,
        "late_fee_amount": money.text(late_fee),
        "late_fee_id": late_fee_id,
        "state": "returned",
        "tool_state": tool_state,
    }


@router.post("/api/bookings/{booking_id}/late-fee/waive")
async def post_waive(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager waives a late fee")
    data = validators.as_object(body)
    reason = validators.req_text(data, "reason", max_len=500)
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] in ("closed", "cancelled"):
            raise Conflict(f"this hire is {booking['state']}: a late fee on it is put right by a correction on the closed hire")
        if booking.get("late_fee_state") == "waived":
            raise Conflict("this late fee was already waived")
        if booking.get("late_fee_state") != "assessed":
            raise Conflict("there is no assessed late fee on this hire to waive")
        fee_rows = t.read("late_fees", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not fee_rows:
            raise Conflict("there is no late fee on this hire")
        fee = fee_rows[0]
        t.update("late_fees", {"state": "waived", "waived_by": caller.user_id, "waived_at": now, "waiver_reason": reason},
                 {"shop_id": shop_id, "booking_id": booking_id})
        t.update("bookings", {"late_fee_state": "waived", "waiver_reason": reason, "waived_by": caller.user_id,
                              "waived_at": now, "updated_at": now},
                 {"shop_id": shop_id, "booking_id": booking_id})
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
        settlement.refresh_open_booking(t, shop_id, fresh)
    audit.record(shop_id, caller.user_id, "late_fee.waived", resource_type="booking", resource_id=booking_id,
                 details={"late_fee_id": fee["late_fee_id"], "reason": reason})
    return {
        "late_fee_id": fee["late_fee_id"],
        "booking_id": booking_id,
        "state": "waived",
        "waived_by": caller.user_id,
        "waived_at": now.isoformat(),
        "waiver_reason": reason,
    }
