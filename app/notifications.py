"""Adapter over the notification block: product notices, their state and read marks.

A notice is raised per tenant and person for a product event and stored in the notification
block (kept in a file under DATA_DIR) before any send, so the person's answer is immediate.
The recipient is always the address the product holds for that account, never an address
typed into a request. Delivery is done by the worker: it hands each open notice's held email
address to the notification block's send_open, which never sends a notice twice. Notice ids
are the block's own notice ids.
"""

from __future__ import annotations

from typing import Any
import time

from fastapi import APIRouter, Depends, Request

from . import db, validation
from factory_stamped import store_blocks
from .email_adapter import send_email as email_block_send
from .errors import ProductError, field_error, not_found, unavailable
from .scope import Viewer
from .auth import require_viewer

router = APIRouter()

KINDS = (
    "contract_proposed", "contract_accepted", "contract_refused", "contract_countered",
    "contract_withdrawn", "contract_closed", "invoice_raised", "invoice_corrected",
    "invoice_cancelled", "credit_recorded", "payment_recorded", "payment_corrected",
    "refund_recorded", "booking_corrected", "booking_overdue", "dispute_raised",
    "dispute_decided", "maintenance_due", "test", "password_reset",
)


def _block_error(out: Any, fallback: str) -> ProductError:
    if isinstance(out, dict):
        reason = out.get("error") or out.get("detail") or fallback
    else:
        reason = fallback
    return unavailable(str(reason))


def _notification_block(action: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        out = store_blocks.run("notification", action=action, input=payload)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    return out if isinstance(out, dict) else {"status": "error", "error": "the notification block gave no answer"}


def _call(action: str, payload: dict[str, Any]) -> dict[str, Any]:
    out = _notification_block(action, payload)
    if not isinstance(out, dict):
        raise unavailable("the notification block gave no answer")
    if out.get("status") == "error":
        raise ProductError(422, str(out.get("error") or "the notice request was refused"))
    return out


def held_email(tenant_id: str, user_id: str) -> str | None:
    rows = db.tenant_db(tenant_id).read("customer_contacts", {"user_id": user_id}, limit=1)
    if not rows:
        return None
    email = (rows[0].get("email") or "").strip()
    return email or None


def _normalize(notice: dict[str, Any]) -> dict[str, Any]:
    deliveries = notice.get("deliveries") or {}
    states = [d.get("state") for d in deliveries.values()]
    unsure = any(s == "sending" for s in states)
    failed = any(s == "failed" for s in states)
    sent = notice.get("state") == "sent"
    channel = next((c for c in deliveries), "email")
    why = None
    for d in deliveries.values():
        if d.get("why"):
            why = d["why"]
            break
    return {
        "id": notice.get("notice_id"),
        "notice_id": notice.get("notice_id"),
        "person_id": notice.get("person_id"),
        "kind": notice.get("kind"),
        "subject": notice.get("subject"),
        "message": notice.get("message"),
        "raised_at": notice.get("raised_at"),
        "read": bool(notice.get("read")),
        "read_at": notice.get("read_at"),
        "state": notice.get("state"),
        "status": notice.get("state"),
        "raised": True,
        "sent": sent,
        "failed": failed,
        "unsure": unsure,
        "channel": channel,
        "error": why,
        "deliveries": deliveries,
    }


def raise_notice(
    tenant_id: str, person_id: str, kind: str, subject: str, message: str,
    payload: dict[str, Any] | None = None,
) -> str | None:
    """Store a notice for a product event before any send. Delivery is the worker's job."""
    if not person_id or not held_email(tenant_id, person_id):
        return None
    data: dict[str, Any] = {
        "tenant_id": tenant_id, "person_id": person_id, "kind": kind,
        "subject": subject, "message": message, "channels": ["email"],
    }
    if payload is not None:
        data["payload"] = payload
    out = _call("notify", data)
    notices = out.get("notices") or []
    if not notices:
        return None
    return notices[0].get("notice_id")


def list_notices(tenant_id: str, person_id: str, only: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"tenant_id": tenant_id, "person_id": person_id, "limit": 200}
    if only:
        payload["only"] = only
    out = _call("notices", payload)
    notices = [_normalize(n) for n in (out.get("notices") or [])]
    unsure = [
        {"id": n["id"], "notice_id": n["id"], "person_id": n.get("person_id"), "channel": n["channel"],
         "since": (n.get("deliveries") or {}).get(n["channel"], {}).get("at")}
        for n in notices if n["unsure"]
    ]
    return {"notices": notices, "count": len(notices), "unsure": unsure}


def list_open_for_tenant(tenant_id: str) -> list[dict[str, Any]]:
    out = _notification_block("notices", {
        "tenant_id": tenant_id, "everyone": True, "only": "open", "limit": 500,
    })
    if not isinstance(out, dict) or out.get("status") == "error":
        return []
    return out.get("notices") or []


def mark_read(tenant_id: str, person_id: str, notice_id: str) -> dict[str, Any]:
    out = _notification_block("mark_read", {
        "tenant_id": tenant_id, "person_id": person_id, "notice_id": notice_id,
    })
    if not isinstance(out, dict) or out.get("status") == "error":
        reason = (out or {}).get("error") if isinstance(out, dict) else "notice not found"
        if "no notice" in str(reason).lower() or "not found" in str(reason).lower():
            raise not_found("notice not found")
        raise ProductError(422, str(reason or "the notice could not be marked read"))
    read_map = out.get("read") or {}
    if notice_id not in read_map:
        raise not_found("notice not found")
    return {"id": notice_id, "read": True}


def deliver_notice(tenant_id: str, notice: dict[str, Any]) -> dict[str, Any] | None:
    """Hand one open notice to the notification block's send_open using the held address."""
    notice_id = notice.get("notice_id")
    person_id = notice.get("person_id")
    if not notice_id or not person_id:
        return None
    email = held_email(tenant_id, person_id)
    if not email:
        return None
    # The held address is put in the block's address book for this send only and taken
    # away again right after, so a notice raised later is still stored first, never sent inline.
    _notification_block("set_preferences", {
        "tenant_id": tenant_id, "person_id": person_id, "addresses": {"email": email},
    })
    try:
        out = _notification_block("send_open", {
            "tenant_id": tenant_id, "notice_id": notice_id,
        })
    finally:
        _notification_block("set_preferences", {
            "tenant_id": tenant_id, "person_id": person_id, "addresses": {"email": None},
        })
    if not isinstance(out, dict):
        return None
    for n in out.get("notices") or []:
        if n.get("notice_id") == notice_id:
            return _normalize(n)
    return None


def send_test_notice(viewer: Viewer, subject: str, message: str) -> dict[str, Any]:
    """Synchronously store and send one notice to the signed-in person's own held email."""
    email = held_email(viewer.tenant_id, viewer.user_id)
    if not email:
        raise not_found("the signed-in account has no held email address")
    out = _call("notify", {
        "tenant_id": viewer.tenant_id, "person_id": viewer.user_id, "kind": "test",
        "subject": subject, "message": message, "channels": ["email"], "to": email,
    })
    notices = out.get("notices") or []
    if not notices:
        raise unavailable("the notice could not be stored")
    norm = _normalize(notices[0])
    sent = bool(out.get("sent")) or norm["sent"]
    return {
        "id": norm["id"], "status": "sent" if sent else "failed", "sent": sent,
        "channel": "email", "error": norm["error"],
    }


def send_reset_email(email: str, token: str, link: str) -> bool:
    """Send a one-time reset link to the held email through the email block.

    The token is never returned in a reply and never stored as a product notice. If the
    email block's provider is not available the notification block's own email channel
    is tried with the same held address.
    """
    subject = "Reset your Fleet101 password"
    body = (
        "A password reset was asked for your Fleet101 account.\n\n"
        f"Use this one-time link to set a new password:\n{link}\n\n"
        "The link works once and ends your other sign-ins. If you did not ask for it, ignore this message."
    )
    for attempt in range(6):
        out = email_block_send(email, subject, body)
        if out.get("sent"):
            return True
        fallback = _notification_block("send", {
            "channel": "email", "to": email, "subject": subject, "message": body,
        })
        if isinstance(fallback, dict) and fallback.get("sent"):
            return True
        if attempt < 5:
            time.sleep(1.0 + 0.5 * attempt)
    return False


# ---------------------------------------------------------------- routes

@router.post("/notifications/test")
def notification_test(viewer: Viewer = Depends(require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    validation.require_fields(body, ["subject", "message"])
    subject = validation.need_str(body.get("subject"), "subject", max_len=200)
    message = validation.need_str(body.get("message"), "message", max_len=4000)
    out = send_test_notice(viewer, subject, message)
    from .audit_adapter import log as audit_log

    audit_log(viewer.tenant_id, viewer.user_id, "notification.test_sent", resource_type="notice",
              resource_id=out["id"], details={"subject": subject, "sent": out["sent"]})
    return out


@router.get("/notifications")
def notifications_list(
    request: Request,
    viewer: Viewer = Depends(require_viewer),
) -> dict[str, Any]:
    only = validation.query_or_none(request, "only")
    if only is not None:
        validation.fixed_set(only, "only", ("unread", "read", "open"))
    return list_notices(viewer.tenant_id, viewer.user_id, only)


@router.post("/notifications/{id}/read")
def notification_read(id: str, viewer: Viewer = Depends(require_viewer)) -> dict[str, Any]:
    notice_id = id.strip()
    if not notice_id:
        raise field_error("id", "a notice id is required")
    out = mark_read(viewer.tenant_id, viewer.user_id, notice_id)
    from .audit_adapter import log as audit_log

    audit_log(viewer.tenant_id, viewer.user_id, "notification.read", resource_type="notice", resource_id=notice_id)
    return out
