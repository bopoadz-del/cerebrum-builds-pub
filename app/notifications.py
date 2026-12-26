"""Durable notices for held people, delivered through the notification block (and email block when configured).

A notice is stored before anything is sent, the API answers at once, and the dispatcher delivers it outside
the request. No request can name a free address or a provider: recipients must be people the product holds.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from factory_stamped.store_blocks import run

from .clock import now_utc
from .config import get_settings
from .errors import not_found, unprocessable
from .store import store

NOTICE_KINDS = ["inspection_request", "inspection_result", "ncr_action", "ncr_escalation", "system"]


def configured_channel() -> tuple[Optional[str], Optional[str]]:
    """(delivery channel, address kind) from the deploy environment only."""
    s = get_settings()
    if s.smtp_url:
        return "smtp", "email"
    if s.notify_webhook_url:
        return "webhook", None
    if s.email_provider:
        return "email", "email"
    if s.sendgrid_api_key or s.smtp_host:
        return "email", "email"
    return None, None


def notice_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "notice_id": row["id"], "recipient_user_id": row.get("recipient_user_id"), "kind": row.get("kind"),
        "subject": row.get("subject"), "message": row.get("message"),
        "delivery_state": row.get("delivery_state") or row.get("status"),
        "status": row.get("status"), "read": bool(row.get("read_at")),
        "created_at": row.get("created_at"), "sent_at": row.get("sent_at"),
    }


def enqueue_notice(customer_id: str, recipient_user_id: str, recipient_email: str, kind: str,
                   subject: str, message: str, idempotency_key: Optional[str] = None,
                   *, channel: Optional[str] = None) -> dict[str, Any]:
    if kind not in NOTICE_KINDS:
        raise unprocessable(f"kind must be one of: {', '.join(NOTICE_KINDS)}", "kind")
    if not isinstance(subject, str) or not subject.strip():
        raise unprocessable("subject is required", "subject")
    if not isinstance(message, str) or not message.strip():
        raise unprocessable("message is required", "message")
    st = store()
    if idempotency_key:
        existing = st.read("notices", {"customer_id": customer_id, "idempotency_key": idempotency_key}, limit=1)
        if existing:
            return existing[0]
    ch, _ = configured_channel()
    chosen = channel if channel is not None else ch
    now = now_utc().isoformat()
    nid = "notice_" + uuid.uuid4().hex
    row = {
        "id": nid, "customer_id": customer_id or "", "recipient_user_id": recipient_user_id,
        "recipient_email": recipient_email or "", "kind": kind, "subject": subject.strip(),
        "message": message, "status": "pending" if chosen else "stored",
        "delivery_state": "pending" if chosen else "outbox", "channel": chosen, "block_notice_id": None, "attempts": 0, "last_error": None,
        "created_at": now, "sent_at": None, "read_at": None, "idempotency_key": idempotency_key,
    }
    try:
        with st.transaction() as t:
            t.insert("notices", row)
    except Exception:
        if idempotency_key:
            existing = st.read("notices", {"customer_id": customer_id, "idempotency_key": idempotency_key}, limit=1)
            if existing:
                return existing[0]
        raise
    return row


def list_notices_for_user(user_id: str) -> dict[str, Any]:
    rows = store().read("notices", {"recipient_user_id": user_id}, order="created_at", limit=200)
    rows = list(reversed(rows))
    unread = sum(1 for r in rows if not r.get("read_at"))
    return {"notices": [notice_view(r) for r in rows], "unread_count": unread}


def mark_notice_read(user_id: str, notice_id: str) -> dict[str, Any]:
    row = store().get("notices", notice_id)
    if not row or row.get("recipient_user_id") != user_id:
        raise not_found("notice")
    if not row.get("read_at"):
        store().update("notices", {"read_at": now_utc().isoformat()}, {"id": notice_id})
    return {"notice_id": notice_id, "read": True}


def notify_held_person(customer_id: str, recipient_user_id: str, kind: str, subject: str, message: str,
                       idempotency_key: Optional[str] = None) -> dict[str, Any]:
    """Only a held person of this customer may receive a notice."""
    from .auth import person_public
    member = store().read("memberships", {"customer_id": customer_id, "user_id": recipient_user_id}, limit=1)
    if not member or member[0].get("blocked"):
        raise not_found("person")
    person = person_public(recipient_user_id)
    if not person or person.get("blocked"):
        raise not_found("person")
    row = enqueue_notice(customer_id, recipient_user_id, person.get("email") or "", kind, subject, message,
                         idempotency_key)
    return {"notice_id": row["id"], "status": row["status"], "delivery_state": row["delivery_state"],
            "created_at": row["created_at"]}


def role_holders_notice(customer_id: str, project_id: str, role: str, kind: str, subject: str, message: str,
                        exclude_user_id: Optional[str] = None) -> int:
    from .auth import person_public
    from .rbac import role_holders
    created = 0
    for holder in role_holders(customer_id, project_id, role):
        uid = holder["user_id"]
        if exclude_user_id and str(uid) == str(exclude_user_id):
            continue
        person = person_public(uid)
        if not person or person.get("blocked"):
            continue
        enqueue_notice(customer_id, uid, person.get("email") or "", kind, subject, message, None)
        created += 1
    return created


def send_email_with_email_block(row: dict[str, Any]) -> dict[str, Any]:
    """Optional direct provider path (EMAIL_PROVIDER=sendgrid|ses|smtp) through the email block, held address only."""
    res = run("email", action="send", input={
        "action": "send", "to": row.get("recipient_email"), "subject": row.get("subject"),
        "body": row.get("message"),
    })
    if res.get("sent"):
        return {"sent": True, "message_id": res.get("message_id"), "delivery": res}
    return {"sent": False, "error": res.get("error") or "the email provider did not take the message"}
