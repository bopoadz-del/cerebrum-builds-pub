"""Damage found on a returned tool: written by workshop staff, approved or withdrawn by the manager only.

A damage charge is never taken from the deposit until the shop manager approves it, and the person who wrote it cannot
approve it. An approval covers the cost it was given for: a changed cost or photo clears it and the new cost waits for
a new approval, while the hire is held open until every charge on it is decided.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Form, Header, UploadFile

from . import audit, booking_rules, clock, events, files, governance, money, settlement, store, validators
from .errors import Conflict, Forbidden, Invalid, NotFound

router = APIRouter()

DECIDABLE = ("pending_approval", "reapproval_required")


def _get_charge(database, shop_id: str, damage_id: str) -> dict:
    rows = database.read("damage_charges", {"shop_id": shop_id, "damage_charge_id": damage_id}, limit=1)
    if not rows:
        raise NotFound("there is no such damage charge in this shop")
    return rows[0]


def charge_reply(row: dict) -> dict:
    return {
        "damage_charge_id": row["damage_charge_id"],
        "booking_id": row["booking_id"],
        "description": row["description"],
        "cost": money.text(row["cost"]),
        "approved_cost": money.text(row["approved_cost"]) if row.get("approved_cost") is not None else None,
        "photo_file_id": row["photo_file_id"],
        "state": row["state"],
        "created_by": row["created_by"],
        "created_at": clock.local_iso(row.get("created_at")),
        "decided_by": row.get("decided_by"),
        "decided_at": clock.local_iso(row.get("decided_at")),
        "reject_reason": row.get("reject_reason"),
        "withdraw_reason": row.get("withdraw_reason"),
    }


def _manager_only(caller, why: str) -> None:
    if caller.role != "manager":
        raise Forbidden(why)


def _tool_number(shop_id: str, booking: dict) -> str:
    rows = store.get().read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
    return rows[0]["number"] if rows else booking["tool_id"]


def create_charge(caller, booking_id: str, data: dict, photo: UploadFile) -> dict:
    shop_id = caller.shop_id
    description = validators.req_text(data, "description", max_len=2000)
    cost = validators.req_money(data, "cost")
    if cost <= 0:
        raise Invalid("cost must be more than zero", field="cost")
    if photo is None or not getattr(photo, "filename", None):
        raise Invalid("photo is required", field="photo")
    raw = photo.file.read()
    if not raw:
        raise Invalid("photo is required", field="photo")
    database = store.get()
    booking = booking_rules.get_booking(shop_id, booking_id)
    if booking["state"] == "cancelled":
        raise Conflict("this booking was called off; damage cannot be written on it")
    if booking["state"] == "closed":
        raise Conflict("this hire is closed; a damage charge cannot be added to a closed hire")
    if not booking.get("returned_on") or booking["state"] != "returned":
        raise Conflict("a damage charge is written on a returned tool: take the tool back first")
    damage_id = uuid.uuid4().hex
    stored = files.store_bytes(shop_id, "damage_charge", damage_id, photo.filename, raw, caller.user_id)
    now = clock.now()
    gate = governance.create_request(shop_id, damage_id, caller.user_id,
                                     {"damage_charge_id": damage_id, "booking_id": booking_id,
                                      "description": description, "cost": money.text(cost),
                                      "photo_file_id": stored["file_id"]})
    request = gate.get("request") or {}
    row = {
        "damage_charge_id": damage_id,
        "shop_id": shop_id,
        "booking_id": booking_id,
        "description": description,
        "cost": cost,
        "approved_cost": None,
        "photo_file_id": stored["file_id"],
        "state": "pending_approval",
        "created_by": caller.user_id,
        "created_at": now,
        "decided_by": None,
        "decided_at": None,
        "reject_reason": None,
        "withdraw_reason": None,
        "gate_request_id": request.get("id"),
        "updated_at": now,
    }
    with store.transaction() as t:
        fresh = t.read("bookings", {"shop_id": shop_id, "booking_id": booking_id}, limit=1)
        if not fresh or fresh[0]["state"] != "returned":
            raise Conflict("this hire is no longer waiting on damage")
        t.insert("damage_charges", row)
    audit.record(shop_id, caller.user_id, "damage.written", resource_type="damage_charge", resource_id=damage_id,
                 details={"booking_id": booking_id, "cost": money.text(cost)})
    events.damage_awaiting_approval(shop_id, {"cost": money.text(cost), "created_by": caller.user_id},
                                    _tool_number(shop_id, booking))
    return charge_reply(row)


def _decide_preconditions(caller, damage_id: str, *, manager: bool, why: str) -> dict:
    database = store.get()
    if manager:
        _manager_only(caller, why)
    charge = _get_charge(database, caller.shop_id, damage_id)
    return charge


def approve_charge(caller, damage_id: str, data: dict) -> dict:
    shop_id = caller.shop_id
    approved_cost = validators.req_money(data, "approved_cost")
    _manager_only(caller, "only the shop manager approves a damage charge")
    database = store.get()
    charge = _get_charge(database, shop_id, damage_id)
    if charge["state"] not in DECIDABLE:
        raise Conflict(f"this damage charge is {charge['state']}; only a pending or reapproval charge can be approved")
    if charge["created_by"] == caller.user_id:
        raise Forbidden("the person who wrote this damage charge cannot approve it")
    if approved_cost != money.as_decimal(charge["cost"]):
        raise Conflict(f"approved_cost is not the cost on this charge now ({money.text(charge['cost'])}); look at the charge again")
    booking = booking_rules.get_booking(shop_id, charge["booking_id"])
    if booking["state"] == "cancelled":
        raise Conflict("the booking of this charge was called off")
    governance.approve(shop_id, damage_id, caller.user_id, charge.get("gate_request_id"))
    governance.require_approved(shop_id, damage_id)
    now = clock.now()
    closed_hire = booking["state"] == "closed"
    with store.transaction() as t:
        fresh = t.read("damage_charges", {"shop_id": shop_id, "damage_charge_id": damage_id}, limit=1)
        if not fresh:
            raise NotFound("there is no such damage charge in this shop")
        current = fresh[0]
        if current["state"] not in DECIDABLE:
            raise Conflict(f"this damage charge is {current['state']}")
        if money.as_decimal(current["cost"]) != approved_cost:
            raise Conflict("the cost changed while it was being approved; look at the charge again")
        t.update("damage_charges", {
            "state": "charged" if closed_hire else "approved",
            "approved_cost": approved_cost,
            "decided_by": caller.user_id,
            "decided_at": now,
            "updated_at": now,
        }, {"shop_id": shop_id, "damage_charge_id": damage_id})
        booking_row = t.read("bookings", {"shop_id": shop_id, "booking_id": current["booking_id"]}, limit=1)[0]
        if closed_hire:
            settlement.recompute_settlement(t, shop_id, booking_row)
        else:
            settlement.refresh_open_booking(t, shop_id, booking_row)
    state = "charged" if closed_hire else "approved"
    corrected_document_id = None
    if closed_hire:
        from . import documents
        booking = booking_rules.get_booking(shop_id, charge["booking_id"])
        tool_number = _tool_number(shop_id, booking)
        booking_for_doc = dict(booking)
        booking_for_doc["_tool_number"] = tool_number
        doc = documents.issue(shop_id, booking_for_doc, "corrected_return_receipt", caller.user_id,
                              corrections_text=(f"damage charge {damage_id} was approved at a new cost of "
                                                f"{money.text(approved_cost)}"))
        corrected_document_id = doc["document_id"]
        customer = store.get().read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
        if customer:
            events.corrected_document(shop_id, booking, customer[0]["name"], tool_number,
                                      "a damage charge was approved at its new cost")
    audit.record(shop_id, caller.user_id, "damage.approved", resource_type="damage_charge", resource_id=damage_id,
                 details={"booking_id": charge["booking_id"], "approved_cost": money.text(approved_cost)})
    events.damage_decided(shop_id, charge, _tool_number(shop_id, booking), "approved")
    return {
        "damage_charge_id": damage_id,
        "state": state,
        "approved_cost": money.text(approved_cost),
        "approved_by": caller.user_id,
        "approved_at": now.isoformat(),
        "corrected_receipt_required": closed_hire,
        "corrected_receipt_document_id": corrected_document_id,
    }


def reject_charge(caller, damage_id: str, data: dict) -> dict:
    shop_id = caller.shop_id
    reason = validators.req_text(data, "reason", max_len=500)
    _manager_only(caller, "only the shop manager rejects a damage charge")
    database = store.get()
    charge = _get_charge(database, shop_id, damage_id)
    if charge["state"] not in DECIDABLE:
        raise Conflict(f"this damage charge is {charge['state']}; only a pending or reapproval charge can be rejected")
    governance.reject(shop_id, damage_id, caller.user_id, reason, charge.get("gate_request_id"))
    now = clock.now()
    with store.transaction() as t:
        fresh = t.read("damage_charges", {"shop_id": shop_id, "damage_charge_id": damage_id}, limit=1)
        if not fresh or fresh[0]["state"] not in DECIDABLE:
            raise Conflict("this damage charge changed while it was being rejected")
        t.update("damage_charges", {
            "state": "rejected", "reject_reason": reason, "decided_by": caller.user_id, "decided_at": now,
            "updated_at": now,
        }, {"shop_id": shop_id, "damage_charge_id": damage_id})
        booking_row = t.read("bookings", {"shop_id": shop_id, "booking_id": charge["booking_id"]}, limit=1)
        if booking_row and booking_row[0]["state"] != "closed":
            settlement.refresh_open_booking(t, shop_id, booking_row[0])
    booking = booking_rules.get_booking(shop_id, charge["booking_id"])
    audit.record(shop_id, caller.user_id, "damage.rejected", resource_type="damage_charge", resource_id=damage_id,
                 details={"booking_id": charge["booking_id"], "reason": reason})
    events.damage_decided(shop_id, charge, _tool_number(shop_id, booking), "rejected")
    return {
        "damage_charge_id": damage_id,
        "state": "rejected",
        "reject_reason": reason,
        "rejected_by": caller.user_id,
        "rejected_at": now.isoformat(),
    }


def withdraw_charge(caller, damage_id: str, data: dict) -> dict:
    shop_id = caller.shop_id
    reason = validators.req_text(data, "reason", max_len=500)
    _manager_only(caller, "only the shop manager withdraws a damage charge")
    database = store.get()
    charge = _get_charge(database, shop_id, damage_id)
    booking = booking_rules.get_booking(shop_id, charge["booking_id"])
    if charge["state"] == "withdrawn":
        raise Conflict("this damage charge was already withdrawn")
    if charge["state"] == "charged" or (booking["state"] == "closed" and charge["state"] == "approved"):
        raise Conflict("this charge is already taken from the deposit of a closed hire; put its cost right by a correction")
    if charge["state"] not in ("pending_approval", "rejected", "reapproval_required", "approved"):
        raise Conflict(f"this damage charge is {charge['state']} and cannot be withdrawn")
    now = clock.now()
    closed_hire = booking["state"] == "closed"
    with store.transaction() as t:
        fresh = t.read("damage_charges", {"shop_id": shop_id, "damage_charge_id": damage_id}, limit=1)
        if not fresh or fresh[0]["state"] == "withdrawn":
            raise Conflict("this damage charge changed while it was being withdrawn")
        t.update("damage_charges", {
            "state": "withdrawn", "withdraw_reason": reason, "decided_by": caller.user_id, "decided_at": now,
            "updated_at": now,
        }, {"shop_id": shop_id, "damage_charge_id": damage_id})
        booking_row = t.read("bookings", {"shop_id": shop_id, "booking_id": charge["booking_id"]}, limit=1)[0]
        if closed_hire:
            settlement.recompute_settlement(t, shop_id, booking_row)
        else:
            settlement.refresh_open_booking(t, shop_id, booking_row)
    if closed_hire:
        from . import documents
        tool_number = _tool_number(shop_id, booking)
        booking_for_doc = dict(booking_rules.get_booking(shop_id, charge["booking_id"]))
        booking_for_doc["_tool_number"] = tool_number
        documents.issue(shop_id, booking_for_doc, "corrected_return_receipt", caller.user_id,
                        corrections_text=f"damage charge {damage_id} was withdrawn ({reason})")
    audit.record(shop_id, caller.user_id, "damage.withdrawn", resource_type="damage_charge", resource_id=damage_id,
                 details={"booking_id": charge["booking_id"], "reason": reason})
    events.damage_decided(shop_id, charge, _tool_number(shop_id, booking), "withdrawn")
    return {
        "damage_charge_id": damage_id,
        "state": "withdrawn",
        "withdraw_reason": reason,
        "withdrawn_by": caller.user_id,
        "withdrawn_at": now.isoformat(),
    }


def revise_charge(caller, damage_id: str, data: dict, photo: UploadFile | None) -> dict:
    """Rewrite the damage: a rejected one goes back to pending, an approved or charged one needs a new approval."""
    shop_id = caller.shop_id
    description = validators.req_text(data, "description", max_len=2000)
    cost = validators.req_money(data, "cost")
    if cost <= 0:
        raise Invalid("cost must be more than zero", field="cost")
    if photo is None or not getattr(photo, "filename", None):
        raise Invalid("photo is required", field="photo")
    raw = photo.file.read()
    if not raw:
        raise Invalid("photo is required", field="photo")
    database = store.get()
    charge = _get_charge(database, shop_id, damage_id)
    if charge["state"] == "withdrawn":
        raise Conflict("this damage charge was withdrawn; a new charge may be written instead")
    booking = booking_rules.get_booking(shop_id, charge["booking_id"])
    if booking["state"] == "cancelled":
        raise Conflict("the booking of this charge was called off")
    now = clock.now()
    stored = files.store_bytes(shop_id, "damage_charge", damage_id, photo.filename, raw, caller.user_id)
    new_photo = stored["file_id"]
    if charge["state"] in ("pending_approval", "rejected"):
        state = "pending_approval"
    else:
        state = "reapproval_required"
    if charge["state"] == "rejected" and charge.get("gate_request_id"):
        pass
    gate = governance.create_request(shop_id, damage_id, charge["created_by"], {
        "damage_charge_id": damage_id, "booking_id": charge["booking_id"], "description": description,
        "cost": money.text(cost), "photo_file_id": new_photo,
    })
    request = gate.get("request") or {}
    with store.transaction() as t:
        fresh = t.read("damage_charges", {"shop_id": shop_id, "damage_charge_id": damage_id}, limit=1)
        if not fresh or fresh[0]["state"] == "withdrawn":
            raise Conflict("this damage charge changed while it was being rewritten")
        values = {
            "description": description, "cost": cost, "photo_file_id": new_photo, "state": state,
            "gate_request_id": request.get("id") or charge.get("gate_request_id"), "updated_at": now,
        }
        if state == "reapproval_required":
            values.update({"approved_cost": None, "decided_by": None, "decided_at": None})
        t.update("damage_charges", values, {"shop_id": shop_id, "damage_charge_id": damage_id})
        booking_row = t.read("bookings", {"shop_id": shop_id, "booking_id": charge["booking_id"]}, limit=1)
        if booking_row and booking_row[0]["state"] != "closed":
            settlement.refresh_open_booking(t, shop_id, booking_row[0])
    from .correction_service import _correction
    if description != charge["description"]:
        _correction(shop_id, entity_type="damage_charge", entity_id=damage_id, booking_id=charge["booking_id"],
                    field_name="description", old_value=charge["description"], new_value=description,
                    reason="damage charge rewritten", who=caller.user_id, now=now)
    if cost != money.as_decimal(charge["cost"]):
        _correction(shop_id, entity_type="damage_charge", entity_id=damage_id, booking_id=charge["booking_id"],
                    field_name="cost", old_value=money.text(charge["cost"]), new_value=money.text(cost),
                    reason="damage charge rewritten", who=caller.user_id, now=now)
    if new_photo != charge["photo_file_id"]:
        _correction(shop_id, entity_type="damage_charge", entity_id=damage_id, booking_id=charge["booking_id"],
                    field_name="photo", old_value=charge["photo_file_id"], new_value=new_photo,
                    reason="damage charge rewritten", who=caller.user_id, now=now,
                    old_file_id=charge["photo_file_id"], new_file_id=new_photo)
    audit.record(shop_id, caller.user_id, "damage.revised", resource_type="damage_charge", resource_id=damage_id,
                 details={"booking_id": charge["booking_id"], "cost": money.text(cost), "state": state})
    if state == "reapproval_required":
        events.damage_reapproval_needed(shop_id, {**charge, "cost": money.text(cost)}, _tool_number(shop_id, booking),
                                        "workshop staff")
    return {
        "damage_charge_id": damage_id,
        "state": state,
        "cost": money.text(cost),
        "photo_file_id": new_photo,
        "requires_new_approval": state == "reapproval_required",
    }


def correct_cost(caller, damage_id: str, data: dict) -> dict:
    """Correct a charge's cost: old_cost must be the cost now; the approval it rested on no longer holds."""
    shop_id = caller.shop_id
    old_cost = validators.req_money(data, "old_cost")
    new_cost = validators.req_money(data, "new_cost")
    reason = validators.req_text(data, "reason", max_len=500)
    if new_cost <= 0:
        raise Invalid("new_cost must be more than zero", field="new_cost")
    database = store.get()
    charge = _get_charge(database, shop_id, damage_id)
    if charge["state"] == "withdrawn":
        raise Conflict("this damage charge was withdrawn; a new charge may be written instead")
    if charge["state"] == "rejected":
        raise Conflict("this damage charge was rejected; rewrite it with revise instead")
    current = money.as_decimal(charge["cost"])
    if old_cost != current:
        raise Conflict(f"old_cost is not the cost on this charge now ({money.text(current)}); look at the charge again")
    state = "pending_approval" if charge["state"] == "pending_approval" else "reapproval_required"
    booking = booking_rules.get_booking(shop_id, charge["booking_id"])
    now = clock.now()
    gate = governance.create_request(shop_id, damage_id, charge["created_by"], {
        "damage_charge_id": damage_id, "booking_id": charge["booking_id"], "description": charge["description"],
        "cost": money.text(new_cost), "photo_file_id": charge["photo_file_id"],
    })
    request = gate.get("request") or {}
    with store.transaction() as t:
        fresh = t.read("damage_charges", {"shop_id": shop_id, "damage_charge_id": damage_id}, limit=1)
        if not fresh or money.as_decimal(fresh[0]["cost"]) != current:
            raise Conflict("the cost changed while it was being corrected; look at the charge again")
        values = {"cost": new_cost, "state": state, "updated_at": now,
                  "gate_request_id": request.get("id") or charge.get("gate_request_id")}
        if state == "reapproval_required":
            values.update({"approved_cost": None, "decided_by": None, "decided_at": None})
        t.update("damage_charges", values, {"shop_id": shop_id, "damage_charge_id": damage_id})
        booking_row = t.read("bookings", {"shop_id": shop_id, "booking_id": charge["booking_id"]}, limit=1)
        if booking_row and booking_row[0]["state"] != "closed":
            settlement.refresh_open_booking(t, shop_id, booking_row[0])
    from .correction_service import _correction
    row = _correction(shop_id, entity_type="damage_charge", entity_id=damage_id, booking_id=charge["booking_id"],
                      field_name="cost", old_value=money.text(current), new_value=money.text(new_cost),
                      reason=reason, who=caller.user_id, now=now)
    entry = audit.record(shop_id, caller.user_id, "damage.cost_corrected", resource_type="damage_charge",
                         resource_id=damage_id, details={"booking_id": charge["booking_id"], "old_cost": money.text(current),
                                                         "new_cost": money.text(new_cost), "reason": reason})
    database.update("corrections", {"audit_entry_id": entry.get("id")},
                    {"correction_id": row["correction_id"], "shop_id": shop_id})
    events.damage_reapproval_needed(shop_id, {**charge, "cost": money.text(current)},
                                    _tool_number(shop_id, booking), "the shop")
    return {
        "correction_id": row["correction_id"],
        "damage_charge_id": damage_id,
        "old_cost": money.text(current),
        "new_cost": money.text(new_cost),
        "state": state,
        "requires_new_approval": state == "reapproval_required",
    }


def _caller(authorization: str | None):
    from . import deps
    return deps.caller_from_header(authorization)


@router.get("/api/bookings/{booking_id}/damage-charges")
async def get_charges(booking_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("bookings.read")
    booking_rules.get_booking(caller.shop_id, booking_id)
    rows = settlement.charges_of(store.get(), caller.shop_id, booking_id)
    return {"damage_charges": [charge_reply(row) for row in rows]}


@router.post("/api/bookings/{booking_id}/damage-charges")
async def post_charge(booking_id: str, description: str | None = Form(None), cost: str | None = Form(None),
                      photo: UploadFile | None = File(None), authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if not caller.may("damage.write"):
        raise Forbidden("only workshop staff or the manager write a damage charge")
    return create_charge(caller, booking_id, {"description": description, "cost": cost}, photo)


@router.post("/api/damage-charges/{damage_id}/approve")
async def post_approve(damage_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    return approve_charge(caller, damage_id, validators.as_object(body))


@router.post("/api/damage-charges/{damage_id}/reject")
async def post_reject(damage_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    return reject_charge(caller, damage_id, validators.as_object(body))


@router.post("/api/damage-charges/{damage_id}/withdraw")
async def post_withdraw(damage_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    return withdraw_charge(caller, damage_id, validators.as_object(body))


@router.post("/api/damage-charges/{damage_id}/revise")
async def post_revise(damage_id: str, description: str | None = Form(None), cost: str | None = Form(None),
                      photo: UploadFile | None = File(None), authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if not caller.may("damage.write"):
        raise Forbidden("only workshop staff or the manager revises a damage charge")
    return revise_charge(caller, damage_id, {"description": description, "cost": cost}, photo)
