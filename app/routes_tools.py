"""Tool create, read, list, change, photo and retire.

Shop-unique number naming the number field, positive two-decimal daily price
and deposit in the configured currency, manager-only price and deposit changes
that leave earlier snapshots alone, and retirement only when not out and with
no future booking.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app import audit_log, clock, db, files_store, money, security
from app.security import CurrentUser, get_current_user

router = APIRouter()

STATUS_FILTER = ("active", "in_repair", "retired")


def _currency() -> str:
    try:
        return money.currency()
    except money.MoneySettingError as exc:
        raise HTTPException(status_code=503, detail=f"Money setting '{exc.setting}' is not set")


def _tool_or_404(database, shop_id: str, tool_id: str) -> dict:
    row = db.one(database, "tools", {"shop_id": shop_id, "tool_id": tool_id})
    if row is None:
        raise HTTPException(status_code=404, detail="tool not found")
    return row


def _tool_out(row: dict, with_repair: bool = False) -> dict:
    out = {
        "tool_id": row["tool_id"],
        "number": row.get("number"),
        "daily_price": money.fmt(row.get("daily_price")),
        "deposit": money.fmt(row.get("deposit")),
        "currency": row.get("currency"),
        "repair_state": row.get("repair_state"),
        "status": row.get("status"),
        "photo_file_id": row.get("photo_file_id"),
    }
    if with_repair:
        out["current_repair_id"] = row.get("current_repair_id")
    return out


async def _form(request: Request, file_field: str):
    form = await request.form()
    data = {k: v for k, v in form.items() if not hasattr(v, "read")}
    upload = form.get(file_field)
    if upload is not None and not hasattr(upload, "read"):
        upload = None
    return data, upload


@router.post("/api/tools", status_code=201)
async def create_tool(request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "prices.manage")
    data, photo = await _form(request, "photo")
    number = security.required_text(data, "number")
    daily_price = security.money_field(data.get("daily_price"), "daily_price")
    deposit = security.money_field(data.get("deposit"), "deposit")
    currency = _currency()
    tool_id = db.new_id("tool")
    stored = None
    if photo is not None:
        content = await photo.read()
        if content:
            stored = files_store.store_bytes(shop_id, content, getattr(photo, "filename", "tool-photo"), {"tool_id": tool_id})
    now = clock.now_utc()
    database = db.get_db()
    if db.one(database, "tools", {"shop_id": shop_id, "number": number}):
        raise HTTPException(status_code=409, detail="Field 'number' is already used by another tool in this shop")

    def write(t):
        if db.one(t, "tools", {"shop_id": shop_id, "number": number}):
            raise HTTPException(status_code=409, detail="Field 'number' is already used by another tool in this shop")
        t.insert(
            "tools",
            {
                "tool_id": tool_id,
                "shop_id": shop_id,
                "number": number,
                "daily_price": daily_price,
                "deposit": deposit,
                "currency": currency,
                "repair_state": "out_of_repair",
                "status": "active",
                "photo_file_id": stored["file_id"] if stored else None,
                "current_repair_id": None,
                "created_at": now,
                "created_by": user.user_id,
                "updated_at": now,
                "retired_at": None,
                "retire_reason": None,
            },
        )
        if stored:
            t.insert(
                "tool_photos",
                {
                    "photo_id": db.new_id("tph"),
                    "shop_id": shop_id,
                    "tool_id": tool_id,
                    "file_id": stored["file_id"],
                    "filename": stored["filename"],
                    "content_type": stored["content_type"],
                    "kind": stored["kind"],
                    "is_image": stored["is_image"],
                    "size": stored["size"],
                    "sha256": stored["sha256"],
                    "uploaded_by": user.user_id,
                    "uploaded_at": now,
                },
            )
        return tool_id

    try:
        db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another tool with this number was created at the same moment; the number is taken")
    audit_log.record(shop_id, user.user_id, "tool.created", "tool", tool_id, {"number": number, "daily_price": str(daily_price), "deposit": str(deposit)})
    row = _tool_or_404(database, shop_id, tool_id)
    return _tool_out(row)


@router.get("/api/tools")
def list_tools(q: str | None = None, status: str | None = None, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "tools.read")
    chosen = None
    if status is not None and str(status).strip():
        chosen = security.fixed_choice(status, "status", STATUS_FILTER)
    database = db.get_db()
    rows = database.read("tools", {"shop_id": shop_id}, order="id")
    term = (q or "").strip().lower()
    out = []
    for row in rows:
        if chosen and row.get("status") != chosen:
            continue
        if term and term not in (row.get("number") or "").lower():
            continue
        out.append(_tool_out(row, with_repair=True))
    return {"tools": out, "count": len(out)}


@router.get("/api/tools/{tool_id}")
def read_tool(tool_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "tools.read")
    database = db.get_db()
    row = _tool_or_404(database, shop_id, tool_id)
    return _tool_out(row, with_repair=True)


@router.patch("/api/tools/{tool_id}")
def change_tool(tool_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "prices.manage")
    database = db.get_db()
    row = _tool_or_404(database, shop_id, tool_id)
    changes: dict = {}
    audit_changes: dict = {}
    if payload.get("number") is not None:
        number = security.required_text(payload, "number")
        other = db.one(database, "tools", {"shop_id": shop_id, "number": number})
        if other is not None and other["tool_id"] != tool_id:
            raise HTTPException(status_code=409, detail="Field 'number' is already used by another tool in this shop")
        if number != row.get("number"):
            audit_changes["number"] = [row.get("number"), number]
        changes["number"] = number
    if payload.get("daily_price") is not None:
        price = security.money_field(payload.get("daily_price"), "daily_price")
        if price != money.dec(row.get("daily_price")):
            audit_changes["daily_price"] = [money.fmt(row.get("daily_price")), str(price)]
        changes["daily_price"] = price
    if payload.get("deposit") is not None:
        dep = security.money_field(payload.get("deposit"), "deposit")
        if dep != money.dec(row.get("deposit")):
            audit_changes["deposit"] = [money.fmt(row.get("deposit")), str(dep)]
        changes["deposit"] = dep
    if not changes:
        raise security.unprocessable("give a number, daily_price or deposit to change")
    changes["updated_at"] = clock.now_utc()
    try:
        database.update("tools", changes, {"shop_id": shop_id, "tool_id": tool_id})
    except Exception as exc:  # noqa: BLE001 - unique guard
        raise HTTPException(status_code=409, detail="Field 'number' is already used by another tool in this shop")
    reason = security.optional_text(payload, "reason")
    if audit_changes:
        audit_log.record(
            shop_id,
            user.user_id,
            "tool.changed",
            "tool",
            tool_id,
            {"changes": audit_changes, "reason": reason},
        )
    updated = _tool_or_404(database, shop_id, tool_id)
    out = _tool_out(updated)
    return {
        "tool_id": out["tool_id"],
        "number": out["number"],
        "daily_price": out["daily_price"],
        "deposit": out["deposit"],
        "currency": out["currency"],
    }


@router.post("/api/tools/{tool_id}/photo")
async def add_tool_photo(tool_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "prices.manage")
    database = db.get_db()
    _tool_or_404(database, shop_id, tool_id)
    data, photo = await _form(request, "photo")
    if photo is None:
        raise security.unprocessable("Field 'photo' is required")
    content = await photo.read()
    if not content:
        raise security.unprocessable("Field 'photo' is required")
    stored = files_store.store_bytes(shop_id, content, getattr(photo, "filename", "tool-photo"), {"tool_id": tool_id})
    now = clock.now_utc()
    database.insert(
        "tool_photos",
        {
            "photo_id": db.new_id("tph"),
            "shop_id": shop_id,
            "tool_id": tool_id,
            "file_id": stored["file_id"],
            "filename": stored["filename"],
            "content_type": stored["content_type"],
            "kind": stored["kind"],
            "is_image": stored["is_image"],
            "size": stored["size"],
            "sha256": stored["sha256"],
            "uploaded_by": user.user_id,
            "uploaded_at": now,
        },
    )
    database.update("tools", {"photo_file_id": stored["file_id"], "updated_at": now}, {"shop_id": shop_id, "tool_id": tool_id})
    audit_log.record(shop_id, user.user_id, "tool.photo_added", "tool", tool_id, {"file_id": stored["file_id"]})
    return {"tool_id": tool_id, "file_id": stored["file_id"], "is_image": stored["is_image"]}


@router.post("/api/tools/{tool_id}/retire")
def retire_tool(tool_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "prices.manage")
    reason = security.required_text(payload, "reason")
    today = clock.today()

    def write(t):
        row = db.one(t, "tools", {"shop_id": shop_id, "tool_id": tool_id})
        if row is None:
            raise HTTPException(status_code=404, detail="tool not found")
        if row.get("status") == "retired":
            raise HTTPException(status_code=409, detail="tool is already retired")
        open_hire = [h for h in t.read("hires", {"shop_id": shop_id, "tool_id": tool_id}) if h.get("status") in ("out", "awaiting_check")]
        if open_hire:
            raise HTTPException(status_code=409, detail="tool is out on a hire and cannot be retired")
        future = [
            b
            for b in t.read("bookings", {"shop_id": shop_id, "tool_id": tool_id})
            if b.get("status") == "booked" and b.get("to_date") is not None and b["to_date"] >= today
        ]
        if future:
            raise HTTPException(status_code=409, detail="tool has a booking on a day still to come and cannot be retired")
        now = clock.now_utc()
        t.update(
            "tools",
            {"status": "retired", "retired_at": now, "retire_reason": reason, "updated_at": now},
            {"shop_id": shop_id, "tool_id": tool_id},
        )
        return now

    try:
        db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another change was in the way; the tool's state now stands as shown")
    audit_log.record(shop_id, user.user_id, "tool.retired", "tool", tool_id, {"reason": reason})
    return {"tool_id": tool_id, "status": "retired"}
