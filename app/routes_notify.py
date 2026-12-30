"""Sends or retries the one notice for a hire to the address already held on
the customer record, never accepts a free destination, never sends twice for
the same hire, reports waiting/sent/failed with the provider's reason, and
returns at once."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from app import db, notify, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


@router.post("/api/hires/{hire_id}/notify")
def notify_hire(hire_id: str, payload: dict = Body(default={}), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")
    database = db.get_db()
    hire = db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id})
    if hire is None:
        raise HTTPException(status_code=404, detail="hire not found")
    rows = database.read("notification_outbox", {"shop_id": shop_id, "hire_id": hire_id, "kind": "handout"}, order="-id", limit=1)
    if not rows:
        raise HTTPException(status_code=404, detail="no notice was queued for this hire")
    notice = rows[0]
    customer = db.one(database, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
    if notice.get("state") == "sent":
        return {"hire_id": hire_id, "notification_state": "sent", "sent": True, "error": None}
    # A corrected address held on the customer record is used for a notice not yet sent.
    current_email = customer.get("email") if notify.looks_like_email(customer.get("email")) else None
    if current_email and current_email != notice.get("recipient"):
        database.update(
            "notification_outbox",
            {"recipient": current_email, "state": "waiting", "error": None},
            {"shop_id": shop_id, "notice_id": notice["notice_id"]},
        )
    row = notify.attempt_send(shop_id, notice["notice_id"])
    state = (row or {}).get("state") or "waiting"
    error = (row or {}).get("error")
    return {"hire_id": hire_id, "notification_state": state, "sent": state == "sent", "error": error}
