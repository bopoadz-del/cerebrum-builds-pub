"""The shop's tools: a number unique in the shop, exact daily price and deposit, photo, state and repairs.

The shop manager alone sets and changes a tool's daily price and deposit, and a change counts for new bookings only:
a booking keeps the rate and figures it was made with.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Header, UploadFile

from . import audit, booking_rules, clock, files, money, store, validators
from .errors import Conflict, Forbidden, Invalid, NotFound

router = APIRouter()

REPAIR_OUTCOMES = ("return_to_service", "out_of_use")


def _caller(authorization: str | None):
    from . import deps
    return deps.caller_from_header(authorization)


def tool_reply(row: dict) -> dict:
    return {
        "tool_id": row["tool_id"],
        "number": row["number"],
        "daily_price": money.text(row["daily_price"]),
        "deposit": money.text(row["deposit"]),
        "photo_file_id": row.get("photo_file_id"),
        "state": row["state"],
        "open_repair_id": row.get("open_repair_id"),
    }


def _get(shop_id: str, tool_id: str) -> dict:
    rows = store.get().read("tools", {"shop_id": shop_id, "tool_id": tool_id}, limit=1)
    if not rows:
        raise NotFound("there is no such tool in this shop")
    return rows[0]


def _number_taken(shop_id: str, number: str, exclude_tool_id: str | None = None, database=None) -> bool:
    database = database or store.get()
    rows = database.read("tools", {"shop_id": shop_id, "number": number}, limit=5)
    return any(row["tool_id"] != exclude_tool_id for row in rows)


@router.get("/api/tools")
async def list_tools(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("tools.read")
    rows = store.get().read("tools", {"shop_id": caller.shop_id}, order="number")
    return {"tools": [tool_reply(row) for row in rows]}


@router.post("/api/tools")
async def post_tool(body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager sets a tool's price and deposit and adds a tool")
    data = validators.as_object(body)
    number = validators.req_text(data, "number", max_len=60)
    daily_price = validators.req_money(data, "daily_price")
    deposit = validators.req_money(data, "deposit")
    shop_id = caller.shop_id
    now = clock.now()
    tool_id = uuid.uuid4().hex
    with store.transaction() as t:
        if _number_taken(shop_id, number, database=t):
            raise Invalid(f"number {number} already belongs to another tool of this shop", field="number")
        t.insert("tools", {
            "tool_id": tool_id, "shop_id": shop_id, "number": number, "daily_price": daily_price,
            "deposit": deposit, "photo_file_id": None, "state": "available", "open_repair_id": None,
            "created_at": now, "created_by": caller.user_id, "updated_at": now,
            "removed_at": None, "removed_by": None,
        })
        t.insert("price_history", {
            "shop_id": shop_id, "tool_id": tool_id, "old_number": number, "new_number": number,
            "old_daily_price": daily_price, "new_daily_price": daily_price, "old_deposit": deposit,
            "new_deposit": deposit, "reason": "tool added", "changed_by": caller.user_id, "changed_at": now,
        })
    audit.record(shop_id, caller.user_id, "tool.created", resource_type="tool", resource_id=tool_id,
                 details={"number": number, "daily_price": money.text(daily_price), "deposit": money.text(deposit)})
    return {"tool_id": tool_id, "number": number, "daily_price": money.text(daily_price),
            "deposit": money.text(deposit), "state": "available"}


@router.get("/api/tools/{tool_id}")
async def get_tool(tool_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("tools.read")
    row = _get(caller.shop_id, tool_id)
    return tool_reply(row)


@router.patch("/api/tools/{tool_id}")
async def patch_tool(tool_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager changes a tool's number, price or deposit")
    data = validators.as_object(body)
    number = validators.req_text(data, "number", max_len=60)
    daily_price = validators.req_money(data, "daily_price")
    deposit = validators.req_money(data, "deposit")
    reason = validators.req_text(data, "reason", max_len=500)
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("tools", {"shop_id": shop_id, "tool_id": tool_id}, limit=1)
        if not rows:
            raise NotFound("there is no such tool in this shop")
        row = rows[0]
        if row["state"] == "removed":
            raise Conflict("this tool was removed; a removed tool is final")
        if _number_taken(shop_id, number, exclude_tool_id=tool_id, database=t):
            raise Invalid(f"number {number} already belongs to another tool of this shop", field="number")
        t.update("tools", {"number": number, "daily_price": daily_price, "deposit": deposit, "updated_at": now},
                 {"shop_id": shop_id, "tool_id": tool_id})
        t.insert("price_history", {
            "shop_id": shop_id, "tool_id": tool_id, "old_number": row["number"], "new_number": number,
            "old_daily_price": row["daily_price"], "new_daily_price": daily_price,
            "old_deposit": row["deposit"], "new_deposit": deposit, "reason": reason,
            "changed_by": caller.user_id, "changed_at": now,
        })
    audit.record(shop_id, caller.user_id, "tool.changed", resource_type="tool", resource_id=tool_id,
                 details={"reason": reason, "old_number": row["number"], "new_number": number,
                          "old_daily_price": money.text(row["daily_price"]), "new_daily_price": money.text(daily_price),
                          "old_deposit": money.text(row["deposit"]), "new_deposit": money.text(deposit)})
    fresh = _get(shop_id, tool_id)
    return {"tool_id": tool_id, "number": fresh["number"], "daily_price": money.text(fresh["daily_price"]),
            "deposit": money.text(fresh["deposit"]), "state": fresh["state"]}


@router.delete("/api/tools/{tool_id}")
async def delete_tool(tool_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager removes a tool")
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("tools", {"shop_id": shop_id, "tool_id": tool_id}, limit=1)
        if not rows:
            raise NotFound("there is no such tool in this shop")
        row = rows[0]
        if row["state"] == "removed":
            raise Conflict("this tool was already removed; removal is final")
        if row["state"] in ("on_hire", "in_repair") or row.get("open_repair_id"):
            raise Conflict(f"a tool is not removed while it is {row['state']}")
        bookings = t.read("bookings", {"shop_id": shop_id, "tool_id": tool_id})
        holding = [b for b in bookings if b["state"] in booking_rules.ACTIVE_BOOKING_STATES]
        if holding:
            raise Conflict(f"a tool is not removed while a booking or an open hire stands on it: {holding[0]['booking_id']} is {holding[0]['state']}")
        t.update("tools", {"state": "removed", "removed_at": now, "removed_by": caller.user_id, "updated_at": now},
                 {"shop_id": shop_id, "tool_id": tool_id})
    audit.record(shop_id, caller.user_id, "tool.removed", resource_type="tool", resource_id=tool_id, details={})
    return {"tool_id": tool_id, "state": "removed"}


@router.post("/api/tools/{tool_id}/photo")
async def post_photo(tool_id: str, photo: UploadFile | None = File(None), authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager keeps a tool's photo")
    if photo is None or not getattr(photo, "filename", None):
        raise Invalid("photo is required", field="photo")
    raw = photo.file.read()
    if not raw:
        raise Invalid("photo is required", field="photo")
    shop_id = caller.shop_id
    row = _get(shop_id, tool_id)
    if row["state"] == "removed":
        raise Conflict("this tool was removed; a removed tool is final")
    stored = files.store_bytes(shop_id, "tool_photo", tool_id, photo.filename, raw, caller.user_id)
    old_file = row.get("photo_file_id")
    store.get().update("tools", {"photo_file_id": stored["file_id"], "updated_at": clock.now()},
                       {"shop_id": shop_id, "tool_id": tool_id})
    audit.record(shop_id, caller.user_id, "tool.photo_replaced", resource_type="tool", resource_id=tool_id,
                 details={"old_file_id": old_file, "new_file_id": stored["file_id"]})
    return {
        "file_id": stored["file_id"],
        "tool_id": tool_id,
        "detected_kind": stored["detected_kind"],
        "safe_to_display": stored["safe_to_display"],
        "size": stored["size"],
    }


def _repair_reply(row: dict) -> dict:
    return {
        "repair_id": row["repair_id"],
        "tool_id": row["tool_id"],
        "reason": row["reason"],
        "started_on": row["started_on"].isoformat(),
        "state": row["state"],
        "opened_by": row["opened_by"],
        "opened_at": clock.local_iso(row.get("opened_at")),
        "closed_on": row["closed_on"].isoformat() if row.get("closed_on") else None,
        "closed_by": row.get("closed_by"),
        "note": row.get("note"),
    }


@router.get("/api/tools/{tool_id}/repairs")
async def get_repairs(tool_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("tools.read")
    _get(caller.shop_id, tool_id)
    rows = store.get().read("repairs", {"shop_id": caller.shop_id, "tool_id": tool_id}, order="id")
    return {"repairs": [_repair_reply(row) for row in rows]}


@router.post("/api/tools/{tool_id}/repairs")
async def post_repair(tool_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if not caller.may("repairs.manage"):
        raise Forbidden("only workshop staff or the manager puts a tool in repair")
    data = validators.as_object(body)
    reason = validators.req_text(data, "reason", max_len=500)
    started_on = validators.req_date(data, "started_on")
    if started_on > clock.today():
        raise Invalid("started_on cannot be in the future", field="started_on")
    shop_id = caller.shop_id
    now = clock.now()
    repair_id = uuid.uuid4().hex
    with store.transaction() as t:
        rows = t.read("tools", {"shop_id": shop_id, "tool_id": tool_id}, limit=1)
        if not rows:
            raise NotFound("there is no such tool in this shop")
        tool = rows[0]
        if tool["state"] == "removed":
            raise Conflict(f"tool {tool['number']} was removed and cannot be put in repair")
        if tool["state"] == "out_of_use":
            raise Conflict(f"tool {tool['number']} is out of use for good")
        if tool["state"] == "on_hire":
            raise Conflict(f"tool {tool['number']} is on hire and cannot be put in repair until it comes back")
        if tool["state"] == "in_repair" or tool.get("open_repair_id"):
            raise Conflict(f"tool {tool['number']} is in repair already (repair {tool.get('open_repair_id')})")
        t.insert("repairs", {
            "repair_id": repair_id, "shop_id": shop_id, "tool_id": tool_id, "reason": reason,
            "started_on": started_on, "state": "open", "opened_by": caller.user_id, "opened_at": now,
            "closed_on": None, "closed_by": None, "closed_at": None, "note": None,
        })
        t.update("tools", {"state": "in_repair", "open_repair_id": repair_id, "updated_at": now},
                 {"shop_id": shop_id, "tool_id": tool_id})
    audit.record(shop_id, caller.user_id, "repair.opened", resource_type="repair", resource_id=repair_id,
                 details={"tool_id": tool_id, "reason": reason, "started_on": started_on.isoformat()})
    return {
        "repair_id": repair_id,
        "tool_id": tool_id,
        "reason": reason,
        "started_on": started_on.isoformat(),
        "state": "open",
        "tool_state": "in_repair",
        "opened_by": caller.user_id,
    }


@router.post("/api/repairs/{repair_id}/close")
async def post_close_repair(repair_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if not caller.may("repairs.manage"):
        raise Forbidden("only workshop staff or the manager closes a repair")
    data = validators.as_object(body)
    outcome = validators.req_choice(data, "outcome", REPAIR_OUTCOMES)
    closed_on = validators.req_date(data, "closed_on")
    note = validators.opt_text(data, "note", max_len=500)
    if outcome == "out_of_use" and caller.role != "manager":
        raise Forbidden("only the shop manager records a tool as out of use")
    if closed_on > clock.today():
        raise Invalid("closed_on cannot be in the future", field="closed_on")
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("repairs", {"shop_id": shop_id, "repair_id": repair_id}, limit=1)
        if not rows:
            raise NotFound("there is no such repair in this shop")
        repair = rows[0]
        if repair["state"] != "open":
            raise Conflict(f"this repair is already {repair['state']}; a repair is closed once")
        if closed_on < repair["started_on"]:
            raise Invalid("closed_on cannot be before the day the repair started", field="closed_on")
        state = "closed_returned" if outcome == "return_to_service" else "closed_out_of_use"
        tool_state = "available" if outcome == "return_to_service" else "out_of_use"
        t.update("repairs", {"state": state, "closed_on": closed_on, "closed_by": caller.user_id,
                             "closed_at": now, "note": note},
                 {"shop_id": shop_id, "repair_id": repair_id})
        t.update("tools", {"state": tool_state, "open_repair_id": None, "updated_at": now},
                 {"shop_id": shop_id, "tool_id": repair["tool_id"]})
    audit.record(shop_id, caller.user_id, "repair.closed", resource_type="repair", resource_id=repair_id,
                 details={"tool_id": repair["tool_id"], "outcome": outcome, "closed_on": closed_on.isoformat(),
                          "note": note})
    return {
        "repair_id": repair_id,
        "tool_id": repair["tool_id"],
        "state": state,
        "tool_state": tool_state,
        "closed_on": closed_on.isoformat(),
        "closed_by": caller.user_id,
    }
