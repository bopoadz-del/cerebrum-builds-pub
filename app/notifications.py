"""Adapter around the notification block: every notice is stored first, sent once, and its state shown as it is.

The channel is SMTP with the product's own settings from the environment (SMTP_URL, SMTP_USER, SMTP_PASS, MAIL_FROM).
A send returns at once after one attempt. A failure stays open and is tried again by send_open on request paths
only (a send, the notice list) - never on a timer, and never twice.
"""

from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, Header

from factory_stamped.store_blocks import run as block_run

from . import clock, config_store, settings, store
from .errors import Forbidden, Invalid, NotFound

router = APIRouter()

KINDS = ("account_notice", "damage_approval_reminder", "test_message")
EVENT_KINDS = (
    "booking_made", "booking_cancelled", "hand_out", "return_settled", "damage_awaiting_approval",
    "damage_decided", "damage_reapproval_needed", "shortfall_recorded", "corrected_document", "account_closed",
)


def _prepare_environment() -> None:
    """Hand the block the product's own settings, by the names the block reads."""
    os.environ["NOTIFY_SMTP_FROM"] = config_store.mail_from()
    url = settings.smtp_url()
    if url:
        os.environ["SMTP_URL"] = url


def held_email(value: str | None) -> str | None:
    """An address the product already holds on a customer or a staff account, or none."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 254 or " " in text or text.count("@") != 1:
        return None
    local, _, domain = text.partition("@")
    if not local or not domain or "." not in domain:
        return None
    return text


def _shown(notice: dict) -> dict:
    return {
        "notice_id": notice["notice_id"],
        "recipient": notice["recipient"],
        "kind": notice["kind"],
        "subject": notice["subject"],
        "message": notice["message"],
        "state": notice["state"],
        "created_at": clock.local_iso(notice.get("created_at")),
        "sent_at": clock.local_iso(notice.get("sent_at")),
        "error": notice.get("error"),
        "attempts": int(notice.get("attempts") or 0),
    }


def _try_block(row: dict) -> dict:
    """One attempt through the notification block; the notice was already stored by us."""
    _prepare_environment()
    payload = {
        "tenant_id": row["shop_id"],
        "person_id": row["recipient"],
        "kind": row["kind"],
        "subject": row["subject"],
        "message": row["message"],
        "channels": ["smtp"],
        "to": row["recipient"],
    }
    try:
        result = block_run("notification", input=payload, action="notify") or {}
    except Exception as exc:  # noqa: BLE001 - a slow or failing service delays only its own message
        return {"sent": False, "error": f"{type(exc).__name__}: {exc}", "block_notice_id": None}
    notices = result.get("notices") or []
    one = notices[0] if notices else {}
    deliveries = one.get("deliveries") or {}
    state = one.get("state")
    sent = bool(result.get("sent")) and state == "sent"
    why = ""
    if not sent:
        for channel, detail in deliveries.items():
            why = detail.get("why") or detail.get("state") or ""
            break
        why = why or result.get("note") or "the mail service did not take it"
    return {"sent": sent, "error": None if sent else str(why)[:300], "block_notice_id": one.get("notice_id")}


def send_notice(shop_id: str, recipient: str, kind: str, subject: str, message: str) -> dict:
    """Store the notice first, then make one attempt. The caller has its answer at once."""
    address = held_email(recipient)
    if not address:
        raise NotFound("no held e-mail address for this person")
    notice_id = uuid.uuid4().hex
    row = {
        "notice_id": notice_id,
        "shop_id": shop_id,
        "recipient": address,
        "kind": kind,
        "subject": subject,
        "message": message,
        "state": "open",
        "block_notice_id": None,
        "created_at": clock.now(),
        "sent_at": None,
        "error": None,
        "attempts": 0,
    }
    store.get().insert("notification_log", row)
    outcome = _try_block(row)
    values = {
        "attempts": 1,
        "block_notice_id": outcome.get("block_notice_id"),
        "state": "sent" if outcome["sent"] else "open",
        "error": outcome.get("error"),
    }
    if outcome["sent"]:
        values["sent_at"] = clock.now()
    store.get().update("notification_log", values, {"notice_id": notice_id, "shop_id": shop_id})
    row.update(values)
    return row


def send_open(shop_id: str) -> int:
    """Try again the notices of this shop that a channel did not take yet."""
    open_rows = store.get().read("notification_log", {"shop_id": shop_id, "state": "open"}, order="id", limit=25)
    if not open_rows:
        return 0
    _prepare_environment()
    sent_now = 0
    for row in open_rows:
        outcome = _try_block(row)
        values = {
            "attempts": int(row.get("attempts") or 0) + 1,
            "block_notice_id": outcome.get("block_notice_id") or row.get("block_notice_id"),
            "state": "sent" if outcome["sent"] else "open",
            "error": outcome.get("error"),
        }
        if outcome["sent"]:
            values["sent_at"] = clock.now()
            sent_now += 1
        store.get().update("notification_log", values, {"notice_id": row["notice_id"], "shop_id": shop_id})
    return sent_now


def list_notices(shop_id: str, limit: int = 100) -> list[dict]:
    rows = store.get().read("notification_log", {"shop_id": shop_id}, order="-id", limit=limit)
    return [_shown(row) for row in rows]


def _caller(authorization: str | None, permission: str):
    from . import deps
    caller = deps.caller_from_header(authorization)
    if not deps.rbac.allowed(caller.role, permission):
        raise Forbidden("this is for the shop manager")
    return caller


@router.post("/api/notifications/send")
async def post_send(payload: dict, authorization: str | None = Header(default=None)):
    caller = _caller(authorization, "notifications.send")
    from . import validators
    staff_id = validators.req_text(payload, "staff_id", max_len=80)
    kind = validators.req_choice(payload, "kind", KINDS)
    staff = store.get().read("staff", {"shop_id": caller.shop_id, "user_id": staff_id}, limit=1)
    if not staff:
        staff = store.get().read("staff", {"shop_id": caller.shop_id, "staff_id": staff_id}, limit=1)
    if not staff:
        raise NotFound("there is no such staff member in this shop")
    member = staff[0]
    if member["state"] != "active":
        raise Invalid("that account is closed", field="staff_id")
    address = held_email(member.get("email"))
    if not address:
        raise Invalid("that staff member has no held e-mail address", field="staff_id")
    subject = f"HireDesk {kind.replace('_', ' ')}"
    message = (
        f"Hello {member['name']}, this is a message from your hire shop through HireDesk. "
        "Please sign in to HireDesk to see your shop's work."
    )
    base = settings.platform_base_url()
    if base:
        message = message + f" Open HireDesk at {base}/"
    row = send_notice(caller.shop_id, address, kind, subject, message)
    send_open(caller.shop_id)
    fresh = store.get().read("notification_log", {"shop_id": caller.shop_id, "notice_id": row["notice_id"]}, limit=1)
    row = fresh[0] if fresh else row
    return {
        "notice_id": row["notice_id"],
        "status": row["state"],
        "sent": row["state"] == "sent",
        "channel": "smtp",
    }


@router.get("/api/notifications")
async def get_notices(authorization: str | None = Header(default=None)):
    caller = _caller(authorization, "notifications.read")
    send_open(caller.shop_id)
    return {"notifications": list_notices(caller.shop_id)}
