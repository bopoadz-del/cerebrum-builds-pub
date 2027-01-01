"""Putting a mistake right: amendments on an open hire, corrections on a closed one, condition corrections.

Nothing is overwritten: every correction keeps the old value beside the new one with who, when and why, and carries
the new value into every total the hire counted in - hire charge, GST, late fee, damage, deposit settlement, the
corrected document and the monthly report. A closed hire stays closed.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Form, Header, UploadFile

from . import audit, booking_rules, clock, documents, events, files, money, settlement, store, validators
from .errors import Conflict, Forbidden, NotFound

router = APIRouter()

CORRECTION_FIELDS = ("daily_price", "from_date", "to_date", "late_fee_amount", "deposit_amount")
CONDITION_STAGES = ("hand_out", "return")


def _correction(shop_id: str, *, entity_type: str, entity_id: str, booking_id: str | None, field_name: str,
                old_value: str | None, new_value: str | None, reason: str, who: str, now,
                old_file_id: str | None = None, new_file_id: str | None = None, audit_entry_id: str | None = None) -> dict:
    row = {
        "correction_id": uuid.uuid4().hex,
        "shop_id": shop_id,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "booking_id": booking_id,
        "field_name": field_name,
        "old_value": old_value,
        "new_value": new_value,
        "old_file_id": old_file_id,
        "new_file_id": new_file_id,
        "reason": reason,
        "corrected_by": who,
        "corrected_at": now,
        "audit_entry_id": audit_entry_id,
    }
    store.get().insert("corrections", row)
    return row


def _correction_reply(row: dict) -> dict:
    return {
        "correction_id": row["correction_id"],
        "booking_id": row["booking_id"],
        "field_name": row["field_name"],
        "old_value": row["old_value"],
        "new_value": row["new_value"],
        "reason": row["reason"],
        "corrected_by": row["corrected_by"],
        "corrected_at": clock.local_iso(row.get("corrected_at")),
        "audit_entry_id": row.get("audit_entry_id"),
    }


def _rewrite_days(t, shop_id: str, tool_id: str, booking_id: str, days) -> None:
    clashes = booking_rules.clashing_days(shop_id, tool_id, days, exclude_booking_id=booking_id, database=t)
    if clashes:
        raise Conflict(f"tool is already booked on these days: {', '.join(d.isoformat() for d in clashes)}")
    t.delete("booking_days", {"shop_id": shop_id, "booking_id": booking_id})
    t.insert_many("booking_days", [{
        "shop_id": shop_id, "tool_id": tool_id, "booking_id": booking_id, "day": day,
    } for day in days])


def _set_late_fee(t, shop_id: str, booking: dict, late_days: int, amount, daily_price, now, *, clear_waiver: bool) -> dict:
    """Write the late fee of a hire from its late days: one late fee per booking, or none when there are no late days."""
    values = dict(booking)
    values["late_days"] = late_days
    values["late_fee_amount"] = money.quantize(amount)
    fee_rows = t.read("late_fees", {"shop_id": shop_id, "booking_id": booking["booking_id"]}, limit=1)
    existing = fee_rows[0] if fee_rows else None
    state = values.get("late_fee_state") or "none"
    if clear_waiver and state in ("waived", "settled"):
        state = "assessed"
        values["waiver_reason"] = None
        values["waived_by"] = None
        values["waived_at"] = None
    if late_days <= 0:
        if existing:
            t.delete("late_fees", {"shop_id": shop_id, "booking_id": booking["booking_id"]})
        values.update({"late_fee_state": "none", "late_fee_amount": money.ZERO, "waiver_reason": None,
                       "waived_by": None, "waived_at": None})
    else:
        state = "assessed" if state == "none" else state
        values["late_fee_state"] = state
        if existing:
            t.update("late_fees", {
                "late_days": late_days, "daily_price": money.quantize(daily_price), "amount": money.quantize(amount),
                "state": state,
                **({"waiver_reason": None, "waived_by": None, "waived_at": None} if clear_waiver else {}),
            }, {"shop_id": shop_id, "booking_id": booking["booking_id"]})
        else:
            t.insert("late_fees", {
                "late_fee_id": uuid.uuid4().hex, "shop_id": shop_id, "booking_id": booking["booking_id"],
                "late_days": late_days, "daily_price": money.quantize(daily_price), "amount": money.quantize(amount),
                "state": state, "created_at": now,
            })
    return values


def amend_booking(caller, booking_id: str, data: dict) -> dict:
    """Amend an open hire (booked, handed_out or returned): re-check days, rewrite day rows, recompute the figures."""
    shop_id = caller.shop_id
    from_date = validators.req_date(data, "from_date")
    to_date = validators.req_date(data, "to_date")
    reason = validators.req_text(data, "reason", max_len=500)
    new_customer_id = validators.opt_text(data, "customer_id", max_len=80)
    days = validators.day_range(from_date, to_date)
    now = clock.now()
    corrections: list[dict] = []
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] not in booking_rules.ACTIVE_BOOKING_STATES:
            raise Conflict(f"a hire that is {booking['state']} takes no amendment"
                           + ("; put a mistake right by a correction on the closed hire" if booking["state"] == "closed" else ""))
        tool = t.read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
        tool = tool[0] if tool else None
        if tool and (tool["state"] in ("in_repair", "out_of_use", "removed") or tool.get("open_repair_id")):
            raise Conflict(f"tool {tool['number']} is {tool['state']} and cannot take these days")
        if new_customer_id and new_customer_id != booking["customer_id"]:
            customer = t.read("customers", {"shop_id": shop_id, "customer_id": new_customer_id}, limit=1)
            if not customer:
                raise NotFound("there is no such customer in this shop")
            if customer[0]["state"] == "removed":
                raise Conflict("that customer was removed")
        if from_date != booking["from_date"] or to_date != booking["to_date"]:
            _rewrite_days(t, shop_id, booking["tool_id"], booking_id, days)
            corrections.append({"field": "from_date", "old": booking["from_date"].isoformat(), "new": from_date.isoformat()})
            corrections.append({"field": "to_date", "old": booking["to_date"].isoformat(), "new": to_date.isoformat()})
        daily_price = money.as_decimal(booking["daily_price"])
        charge = money.quantize(daily_price * len(days))
        values = {
            "from_date": from_date, "to_date": to_date, "hire_charge": charge,
            "customer_id": new_customer_id or booking["customer_id"], "updated_at": now,
        }
        if new_customer_id and new_customer_id != booking["customer_id"]:
            corrections.append({"field": "customer_id", "old": booking["customer_id"], "new": new_customer_id})
        booking = {**booking, **values}
        if booking["state"] == "returned" and booking.get("returned_on"):
            late_days = max(0, (booking["returned_on"] - to_date).days)
            new_fee = money.quantize(daily_price * late_days)
            changed = late_days != int(booking.get("late_days") or 0) or new_fee != money.as_decimal(booking.get("late_fee_amount") or 0)
            booking = _set_late_fee(t, shop_id, booking, late_days, new_fee, daily_price, now, clear_waiver=changed)
            values.update({"late_days": booking["late_days"], "late_fee_amount": booking["late_fee_amount"],
                           "late_fee_state": booking["late_fee_state"], "waiver_reason": booking.get("waiver_reason"),
                           "waived_by": booking.get("waived_by"), "waived_at": booking.get("waived_at")})
            if changed:
                corrections.append({"field": "late_fee_amount", "old": money.text(rows[0].get("late_fee_amount") or 0),
                                    "new": money.text(new_fee)})
        t.update("bookings", values, {"shop_id": shop_id, "booking_id": booking_id})
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
        settlement.refresh_open_booking(t, shop_id, fresh)
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
        correction_id = None
        for item in corrections:
            row = _correction_in(t, shop_id, booking_id, item["field"], item["old"], item["new"], reason, caller.user_id, now)
            correction_id = row["correction_id"]
    audit.record(shop_id, caller.user_id, "booking.amended", resource_type="booking", resource_id=booking_id,
                 details={"reason": reason, "changes": corrections})
    return {
        "booking_id": booking_id,
        "from_date": fresh["from_date"].isoformat(),
        "to_date": fresh["to_date"].isoformat(),
        "customer_id": fresh["customer_id"],
        "daily_price": money.text(fresh["daily_price"]),
        "hire_charge": money.text(fresh["hire_charge"]),
        "late_days": int(fresh.get("late_days") or 0),
        "late_fee_amount": money.text(fresh.get("late_fee_amount") or 0),
        "state": fresh["state"],
        "correction_id": correction_id,
    }


def _correction_in(t, shop_id: str, booking_id: str, field_name: str, old_value, new_value, reason: str,
                   who: str, now) -> dict:
    row = {
        "correction_id": uuid.uuid4().hex,
        "shop_id": shop_id,
        "entity_type": "booking",
        "entity_id": booking_id,
        "booking_id": booking_id,
        "field_name": field_name,
        "old_value": None if old_value is None else str(old_value),
        "new_value": None if new_value is None else str(new_value),
        "old_file_id": None,
        "new_file_id": None,
        "reason": reason,
        "corrected_by": who,
        "corrected_at": now,
        "audit_entry_id": None,
    }
    t.insert("corrections", row)
    return row


def correct_closed_hire(caller, booking_id: str, data: dict) -> dict:
    """Put a wrong value on a closed hire right: keep the old beside the new, recompute everything, issue a corrected receipt."""
    shop_id = caller.shop_id
    field_name = validators.req_choice(data, "field_name", CORRECTION_FIELDS)
    old_value = validators.req_text(data, "old_value", max_len=80)
    new_value_raw = validators.req_text(data, "new_value", max_len=80)
    reason = validators.req_text(data, "reason", max_len=500)
    if field_name == "daily_price":
        if not caller.may("pricing.manage"):
            raise Forbidden("only the shop manager corrects a daily price")
    elif not (caller.may("bookings.write") or caller.may("pricing.manage")):
        raise Forbidden("only the role that entered the value, or the shop manager, corrects it")
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not rows:
            raise NotFound("there is no such booking in this shop")
        booking = rows[0]
        if booking["state"] != "closed":
            raise Conflict("a correction on the closed hire is for a closed hire only; use amend on an open hire")
        deposit = settlement._deposit_row(t, shop_id, booking_id)
        if field_name == "daily_price":
            current = money.text(booking["daily_price"])
        elif field_name == "from_date":
            current = booking["from_date"].isoformat()
        elif field_name == "to_date":
            current = booking["to_date"].isoformat()
        elif field_name == "late_fee_amount":
            current = money.text(booking.get("late_fee_amount") or 0)
        else:
            current = money.text((deposit or {}).get("amount") or 0)
        given_old = old_value.strip()
        if field_name not in ("from_date", "to_date"):
            try:
                given_old = money.text(given_old)
            except Exception:  # noqa: BLE001
                pass
        if given_old != current:
            raise Conflict(f"old_value is not the value on the record now ({current}); look at the hire again")
        values = dict(booking)
        clear_waiver = False
        if field_name == "daily_price":
            new_price = money.as_decimal(new_value_raw, "new_value")
            values["daily_price"] = new_price
            values["hire_charge"] = money.quantize(new_price * int((values["to_date"] - values["from_date"]).days + 1))
            late_days = int(values.get("late_days") or 0)
            new_fee = money.quantize(new_price * late_days)
            clear_waiver = True
            values = _set_late_fee(t, shop_id, values, late_days, new_fee, new_price, now, clear_waiver=True)
            new_text = money.text(new_price)
        elif field_name in ("from_date", "to_date"):
            parsed = clock.parse_day(new_value_raw, "new_value")
            from_date = parsed if field_name == "from_date" else booking["from_date"]
            to_date = parsed if field_name == "to_date" else booking["to_date"]
            if to_date < from_date:
                raise Conflict("to_date would be before from_date")
            days = booking_rules.days_between(from_date, to_date)
            _rewrite_days(t, shop_id, booking["tool_id"], booking_id, days)
            values["from_date"], values["to_date"] = from_date, to_date
            daily_price = money.as_decimal(booking["daily_price"])
            values["hire_charge"] = money.quantize(daily_price * len(days))
            returned_on = booking.get("returned_on") or to_date
            late_days = max(0, (returned_on - to_date).days)
            new_fee = money.quantize(daily_price * late_days)
            changed = late_days != int(booking.get("late_days") or 0) or new_fee != money.as_decimal(booking.get("late_fee_amount") or 0)
            values = _set_late_fee(t, shop_id, values, late_days, new_fee, daily_price, now, clear_waiver=changed)
            new_text = parsed.isoformat()
        elif field_name == "late_fee_amount":
            new_fee = money.as_decimal(new_value_raw, "new_value")
            late_days = int(booking.get("late_days") or 0)
            values = _set_late_fee(t, shop_id, values, late_days, new_fee, booking["daily_price"], now, clear_waiver=True)
            new_text = money.text(new_fee)
        else:
            new_amount = money.as_decimal(new_value_raw, "new_value")
            t.update("deposits", {"amount": new_amount}, {"shop_id": shop_id, "booking_id": booking_id})
            new_text = money.text(new_amount)
        t.update("bookings", {
            "daily_price": values["daily_price"], "from_date": values["from_date"], "to_date": values["to_date"],
            "hire_charge": values["hire_charge"], "late_days": values.get("late_days"),
            "late_fee_amount": values.get("late_fee_amount"), "late_fee_state": values.get("late_fee_state"),
            "waiver_reason": values.get("waiver_reason"), "waived_by": values.get("waived_by"),
            "waived_at": values.get("waived_at"), "updated_at": now,
        }, {"shop_id": shop_id, "booking_id": booking_id})
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
        settlement.recompute_settlement(t, shop_id, fresh)
        row = _correction_in(t, shop_id, booking_id, field_name, current, new_text, reason, caller.user_id, now)
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)[0]
    tool = store.get().read("tools", {"shop_id": shop_id, "tool_id": fresh["tool_id"]}, limit=1)
    booking_for_doc = dict(fresh)
    booking_for_doc["_tool_number"] = tool[0]["number"] if tool else fresh["tool_id"]
    document = documents.issue(shop_id, booking_for_doc, "corrected_return_receipt", caller.user_id,
                               correction_id=row["correction_id"],
                               corrections_text=f"{field_name} was put right from {current} to {new_text} ({reason})")
    entry = audit.record(shop_id, caller.user_id, "correction.recorded", resource_type="booking", resource_id=booking_id,
                         details={"correction_id": row["correction_id"], "field_name": field_name,
                                  "old_value": current, "new_value": new_text, "reason": reason})
    store.get().update("corrections", {"audit_entry_id": entry.get("id")}, {"correction_id": row["correction_id"], "shop_id": shop_id})
    customer = store.get().read("customers", {"shop_id": shop_id, "customer_id": fresh["customer_id"]}, limit=1)
    if customer:
        events.corrected_document(shop_id, fresh, customer[0]["name"],
                                  tool[0]["number"] if tool else fresh["tool_id"],
                                  f"{field_name} from {current} to {new_text}")
    return {
        "correction_id": row["correction_id"],
        "booking_id": booking_id,
        "field_name": field_name,
        "old_value": current,
        "new_value": new_text,
        "corrected_by": caller.user_id,
        "corrected_at": now.isoformat(),
        "corrected_receipt_document_id": document["document_id"],
    }


def correct_condition(caller, booking_id: str, data: dict, photo: UploadFile | None, reason: str, stage: str) -> dict:
    """Put a hand-out or return condition (and its photo) right: old text and original photo kept with who, when, why."""
    shop_id = caller.shop_id
    stage = validators.req_choice({"stage": stage}, "stage", CONDITION_STAGES)
    condition = validators.req_text({"condition": data.get("condition")}, "condition", max_len=2000)
    reason = validators.req_text({"reason": reason}, "reason", max_len=500)
    now = clock.now()
    booking = booking_rules.get_booking(shop_id, booking_id)
    if stage == "hand_out":
        if not booking.get("hand_out_condition"):
            raise Conflict("no hand-out condition is recorded on this hire yet")
        old_text = booking.get("hand_out_condition")
        old_photo = next(iter(booking.get("hand_out_photo_ids") or []), None)
        field_name = "hand_out_condition"
    else:
        if not booking.get("returned_on"):
            raise Conflict("no return condition is recorded on this hire yet; take the tool back first")
        old_text = booking.get("return_condition")
        old_photo = next(iter(booking.get("return_photo_ids") or []), None)
        field_name = "return_condition"
    new_photo = old_photo
    if photo is not None and getattr(photo, "filename", None) is not None:
        raw = await_bytes(photo)
        if raw:
            stored = files.store_bytes(shop_id, "booking_condition", booking_id, photo.filename, raw, caller.user_id)
            new_photo = stored["file_id"]
    correction = _correction(shop_id, entity_type="booking", entity_id=booking_id, booking_id=booking_id,
                             field_name=field_name, old_value=old_text, new_value=condition, reason=reason,
                             who=caller.user_id, now=now, old_file_id=old_photo, new_file_id=new_photo)
    values = {"updated_at": now}
    if stage == "hand_out":
        values["hand_out_condition"] = condition
        values["hand_out_photo_ids"] = [new_photo] if new_photo else []
    else:
        values["return_condition"] = condition
        values["return_photo_ids"] = [new_photo] if new_photo else []
    database = store.get()
    database.update("bookings", values, {"shop_id": shop_id, "booking_id": booking_id})
    fresh = booking_rules.get_booking(shop_id, booking_id)
    corrected_document_id = None
    if fresh["state"] == "closed":
        tool = database.read("tools", {"shop_id": shop_id, "tool_id": fresh["tool_id"]}, limit=1)
        booking_for_doc = dict(fresh)
        booking_for_doc["_tool_number"] = tool[0]["number"] if tool else fresh["tool_id"]
        document = documents.issue(shop_id, booking_for_doc, "corrected_return_receipt", caller.user_id,
                                   correction_id=correction["correction_id"],
                                   corrections_text=f"the {field_name.replace('_', ' ')} was put right ({reason})")
        corrected_document_id = document["document_id"]
        customer = database.read("customers", {"shop_id": shop_id, "customer_id": fresh["customer_id"]}, limit=1)
        if customer:
            events.corrected_document(shop_id, fresh, customer[0]["name"], booking_for_doc["_tool_number"],
                                      f"the {field_name.replace('_', ' ')} was put right")
    entry = audit.record(shop_id, caller.user_id, "condition.corrected", resource_type="booking", resource_id=booking_id,
                         details={"correction_id": correction["correction_id"], "stage": stage, "reason": reason})
    database.update("corrections", {"audit_entry_id": entry.get("id")},
                    {"correction_id": correction["correction_id"], "shop_id": shop_id})
    return {
        "booking_id": booking_id,
        "stage": stage,
        "condition": condition,
        "photo_file_id": new_photo,
        "old_photo_file_id": old_photo,
        "correction_id": correction["correction_id"],
        "corrected_receipt_document_id": corrected_document_id,
    }


def await_bytes(upload: UploadFile) -> bytes:
    if upload is None:
        return b""
    try:
        upload.file.seek(0)
    except Exception:  # noqa: BLE001
        pass
    return upload.file.read()


def correct_cost(caller, damage_id: str, data: dict) -> dict:
    """Correct a damage charge's cost: the old value and reason kept, the approval no longer holds."""
    from . import api_damage
    return api_damage.correct_cost(caller, damage_id, data)


@router.post("/api/bookings/{booking_id}/amend")
async def post_amend(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    caller.require("bookings.write", "only counter staff or the manager amend a booking")
    return amend_booking(caller, booking_id, validators.as_object(body))


@router.post("/api/bookings/{booking_id}/corrections")
async def post_corrections(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    if not (caller.may("corrections.manage") or caller.may("bookings.write")):
        raise Forbidden("only the shop manager or the role that entered the value puts a closed hire right")
    return correct_closed_hire(caller, booking_id, validators.as_object(body))


@router.get("/api/bookings/{booking_id}/corrections")
async def get_corrections(booking_id: str, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    caller.require("bookings.read")
    booking_rules.get_booking(caller.shop_id, booking_id)
    rows = store.get().read("corrections", {"shop_id": caller.shop_id, "booking_id": booking_id}, order="id")
    out = []
    for row in rows:
        item = _correction_reply(row)
        item["old_file_id"] = row.get("old_file_id")
        item["new_file_id"] = row.get("new_file_id")
        item["entity_type"] = row.get("entity_type")
        item["entity_id"] = row.get("entity_id")
        out.append(item)
    return {"corrections": out}


@router.patch("/api/bookings/{booking_id}/condition")
async def patch_condition(booking_id: str, stage: str | None = Form(None), condition: str | None = Form(None),
                          reason: str | None = Form(None), photo: UploadFile | None = File(None),
                          authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    if not (caller.may("corrections.manage") or caller.may("bookings.write") or caller.may("damage.write")):
        raise Forbidden("only the shop manager or the role that entered the condition puts it right")
    return correct_condition(caller, booking_id, {"condition": condition}, photo, reason, stage)


@router.post("/api/damage-charges/{damage_id}/correct-cost")
async def post_correct_cost(damage_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    if not (caller.may("damage.write") or caller.may("damage.approve")):
        raise Forbidden("only workshop staff or the shop manager corrects a damage cost")
    return correct_cost(caller, damage_id, validators.as_object(body))
