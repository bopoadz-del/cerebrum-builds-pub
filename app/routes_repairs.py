"""Workshop staff or manager starts, lists and finishes repairs.

One open repair per tool, reason and in-day required, out-day on or after
in-day and not in the future, history kept, and an open repair blocks booking
and hand-out.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from app import audit_log, clock, db, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


@router.post("/api/tools/{tool_id}/repairs", status_code=201)
def start_repair(tool_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "repairs.manage")
    reason = security.required_text(payload, "reason")
    in_date = security.date_field(payload.get("in_date"), "in_date")
    today = clock.today()
    if in_date > today:
        raise security.unprocessable("Field 'in_date' cannot be in the future")

    def write(t):
        tool = db.one(t, "tools", {"shop_id": shop_id, "tool_id": tool_id})
        if tool is None:
            raise HTTPException(status_code=404, detail="tool not found")
        if tool.get("status") == "retired":
            raise HTTPException(status_code=409, detail="a retired tool cannot go into repair")
        open_repairs = [r for r in t.read("repairs", {"shop_id": shop_id, "tool_id": tool_id}) if r.get("status") == "open"]
        if open_repairs or tool.get("status") == "in_repair":
            raise HTTPException(status_code=409, detail="this tool is already in repair")
        repair_id = db.new_id("rep")
        now = clock.now_utc()
        t.insert(
            "repairs",
            {
                "repair_id": repair_id,
                "shop_id": shop_id,
                "tool_id": tool_id,
                "reason": reason,
                "in_date": in_date,
                "out_date": None,
                "status": "open",
                "note": None,
                "started_by": user.user_id,
                "started_at": now,
                "finished_by": None,
                "finished_at": None,
            },
        )
        t.update(
            "tools",
            {"status": "in_repair", "repair_state": "in_repair", "current_repair_id": repair_id, "updated_at": now},
            {"shop_id": shop_id, "tool_id": tool_id},
        )
        return repair_id, now

    try:
        repair_id, now = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another repair change was in the way; the tool's state now stands as shown")
    audit_log.record(shop_id, user.user_id, "repair.started", "tool", tool_id, {"repair_id": repair_id, "reason": reason, "in_date": in_date.isoformat()})
    return {"repair_id": repair_id, "tool_id": tool_id, "status": "open", "in_date": in_date}


@router.get("/api/tools/{tool_id}/repairs")
def list_repairs(tool_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "tools.read")
    database = db.get_db()
    if db.one(database, "tools", {"shop_id": shop_id, "tool_id": tool_id}) is None:
        raise HTTPException(status_code=404, detail="tool not found")
    rows = database.read("repairs", {"shop_id": shop_id, "tool_id": tool_id}, order="id")
    repairs = [
        {
            "repair_id": r["repair_id"],
            "tool_id": r["tool_id"],
            "reason": r.get("reason"),
            "in_date": r.get("in_date"),
            "out_date": r.get("out_date"),
            "status": r.get("status"),
            "note": r.get("note"),
            "started_by": r.get("started_by"),
            "finished_by": r.get("finished_by"),
        }
        for r in rows
    ]
    return {"repairs": repairs, "count": len(repairs)}


@router.post("/api/repairs/{repair_id}/finish")
def finish_repair(repair_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "repairs.manage")
    out_date = security.date_field(payload.get("out_date"), "out_date")
    note = security.optional_text(payload, "note")
    today = clock.today()
    if out_date > today:
        raise security.unprocessable("Field 'out_date' cannot be in the future")

    def write(t):
        repair = db.one(t, "repairs", {"shop_id": shop_id, "repair_id": repair_id})
        if repair is None:
            raise HTTPException(status_code=404, detail="repair not found")
        if repair.get("status") != "open":
            raise HTTPException(status_code=409, detail="this repair is already finished")
        if repair.get("in_date") is not None and out_date < repair["in_date"]:
            raise security.unprocessable("Field 'out_date' cannot be before the in date")
        now = clock.now_utc()
        t.update(
            "repairs",
            {"status": "finished", "out_date": out_date, "note": note, "finished_by": user.user_id, "finished_at": now},
            {"shop_id": shop_id, "repair_id": repair_id},
        )
        tool = db.one(t, "tools", {"shop_id": shop_id, "tool_id": repair["tool_id"]})
        if tool is not None and tool.get("status") != "retired":
            t.update(
                "tools",
                {"status": "active", "repair_state": "out_of_repair", "current_repair_id": None, "updated_at": now},
                {"shop_id": shop_id, "tool_id": repair["tool_id"]},
            )
        return repair["tool_id"], repair["in_date"]

    try:
        tool_id, in_date = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another repair change was in the way; the repair now stands as shown")
    audit_log.record(shop_id, user.user_id, "repair.finished", "tool", tool_id, {"repair_id": repair_id, "out_date": out_date.isoformat()})
    return {
        "repair_id": repair_id,
        "tool_id": tool_id,
        "status": "finished",
        "in_date": in_date,
        "out_date": out_date,
    }
