"""Outbound email on one channel.

Every send goes through the notification adapter (real SMTP with SMTP_URL,
SMTP_PASS and HANDY_EMAIL_FROM from the deploy environment).  The product's own
event emails (bid received, bid awarded, invoice on payment) and an
admin-triggered email to a stored user are recorded with their real delivery
status and bounded retry count; a failed send is reported as failed and never
as sent.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from . import config, db, security
from .adapters import notification_adapter as email_adapter
from .models import (
    NOTIFICATION_CHANNELS,
    notification_reply,
    read_json_object,
    require_fixed,
    require_fields,
    require_text,
    unprocessable,
)

router = APIRouter()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _record_attempt(to_user_id, to_email: str, subject: str, body: str, event: str, result: dict) -> dict:
    notification_id = _new_id("ntf")
    row = {
        "notification_id": notification_id,
        "to_user_id": to_user_id,
        "to_email": to_email,
        "channel": result.get("channel") or "email",
        "subject": subject,
        "body": body,
        "event": event,
        "status": result["status"],
        "sent": 1 if result.get("sent") else 0,
        "attempts": int(result.get("attempts") or 1),
        "message_id": result.get("message_id"),
        "error": result.get("error"),
        "created_at": config.now_iso(),
    }
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO notifications(notification_id, to_user_id, to_email, channel, subject, body, event, "
            "status, sent, attempts, message_id, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["notification_id"], row["to_user_id"], row["to_email"], row["channel"], row["subject"],
             row["body"], row["event"], row["status"], row["sent"], row["attempts"], row["message_id"],
             row["error"], row["created_at"]),
        )
        saved = conn.execute("SELECT * FROM notifications WHERE notification_id=?",
                             (notification_id,)).fetchone()
    return dict(saved)


def _send_attempt(to_user_id, to_email: str, subject: str, body: str, event: str) -> dict:
    if not to_email:
        result = {"channel": "email", "status": "failed", "sent": False, "attempts": 1,
                  "message_id": None, "error": "recipient email is missing"}
    else:
        try:
            result = email_adapter.send_email(to_email, subject, body)
        except Exception as exc:  # never report an unsent message as sent
            result = {"channel": "email", "status": "failed", "sent": False, "attempts": 1,
                      "message_id": None, "error": f"{type(exc).__name__}: {exc}"}
    return _record_attempt(to_user_id, to_email, subject, body, event, result)


def _stored_user(user_id: str):
    if not user_id:
        return None
    with db.transaction() as conn:
        return conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def send_bid_received(job: dict, bid: dict, customer_user_id: str, contractor_name: str) -> dict | None:
    user = _stored_user(customer_user_id)
    if not user:
        return None
    amount = float(bid["amount_aed"])
    subject = f"New bid on your Handy job {job['job_id']}"
    body = (
        f"Hello {user['full_name']},\n\n"
        f"{contractor_name} placed a bid of AED {amount:.2f} on your job {job['job_id']} "
        f"({job['trade_category']}): {job['description']}.\n"
        f"Estimated duration: {bid['duration_days']} day(s).\n\n"
        f"Sign in to Handy to review the bids.\n"
    )
    return _send_attempt(customer_user_id, user["email"], subject, body, "bid_received")


def send_bid_awarded(job: dict, bid: dict, contractor_user_id: str, customer_name: str) -> dict | None:
    user = _stored_user(contractor_user_id)
    if not user:
        return None
    amount = float(bid["amount_aed"])
    subject = f"Your bid was awarded: {job['job_id']}"
    body = (
        f"Hello {user['full_name']},\n\n"
        f"Your bid of AED {amount:.2f} on job {job['job_id']} ({job['trade_category']}) has been awarded "
        f"by {customer_name}. The agreed price is AED {amount:.2f}.\n"
        f"Sign in to Handy to start the job.\n"
    )
    return _send_attempt(contractor_user_id, user["email"], subject, body, "bid_awarded")


def send_invoice_on_payment(job: dict, invoice: dict, customer_user_id: str) -> dict | None:
    user = _stored_user(customer_user_id)
    if not user:
        return None
    subject = f"Invoice for your paid Handy job {job['job_id']}"
    body = (
        f"Hello {user['full_name']},\n\n"
        f"Your payment for job {job['job_id']} ({job['trade_category']}) has been released.\n"
        f"Invoice {invoice['invoice_id']} (version {invoice['version']}, {invoice['kind']}):\n"
        f"  Agreed price: AED {float(invoice['agreed_price_aed']):.2f}\n"
        f"  Platform fee: AED {float(invoice['fee_aed']):.2f}\n"
        f"  VAT: AED {float(invoice['vat_aed']):.2f}\n"
        f"  Contractor net: AED {float(invoice['contractor_net_aed']):.2f}\n"
        f"  Currency: {invoice['currency']}\n"
        f"  Rounding: {invoice.get('rounding_rule') or ''}\n"
    )
    return _send_attempt(customer_user_id, user["email"], subject, body, "invoice_on_payment")


@router.post("/v1/admin/notifications")
async def admin_send_notification(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    data = await read_json_object(request)
    require_fields(data, ["to_user_id", "channel", "subject", "message"])
    channel = require_fixed(data.get("channel"), "channel", NOTIFICATION_CHANNELS)
    subject = require_text(data, "subject", max_len=300)
    message = require_text(data, "message", max_len=5000)
    to_user_id = data.get("to_user_id")
    if not isinstance(to_user_id, str) or not to_user_id.strip():
        raise unprocessable("to_user_id", "must be the user id of a stored user")
    target = _stored_user(to_user_id.strip())
    if not target:
        raise unprocessable("to_user_id", "is not a stored user; email goes only to addresses the product already holds")
    saved = _send_attempt(target["user_id"], target["email"], subject, message, "admin")
    return {
        "notification_id": saved["notification_id"],
        "to_user_id": saved["to_user_id"],
        "channel": saved["channel"],
        "subject": saved["subject"],
        "status": saved["status"],
        "sent": bool(saved["sent"]),
        "attempts": saved["attempts"],
        "message_id": saved["message_id"],
        "error": saved["error"],
    }


@router.get("/v1/admin/notifications")
def admin_list_notifications(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications ORDER BY created_at DESC, notification_id DESC"
        ).fetchall()
    return [notification_reply(row) for row in rows]
