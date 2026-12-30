"""Adapter over the notification and email Store blocks.

Stores the notice first in the product's own durable notification_outbox,
fixes the recipient to the e-mail already held on the customer record, sends
through the real configured provider, records waiting/sent/failed with the
provider's reason, retries open notices without sending twice and never delays
the hand-out.
"""

from __future__ import annotations

import re
import threading

from factory_stamped.store_blocks import run

from app import clock, config, db as db_mod

_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}


def looks_like_email(value: str | None) -> bool:
    return bool(isinstance(value, str) and _EMAIL_RE.fullmatch(value.strip()))


def _notice_lock(notice_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(notice_id)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[notice_id] = lock
        return lock


def queue_notice(
    db,
    *,
    shop_id: str,
    kind: str,
    message: str,
    subject: str,
    recipient: str | None,
    hire_id: str | None = None,
    booking_id: str | None = None,
) -> str:
    """Store what is to be sent before anything is sent; returns the notice id."""
    notice_id = db_mod.new_id("ntf")
    clean_recipient = recipient.strip() if looks_like_email(recipient) else None
    state = "waiting" if clean_recipient else "none"
    error = None if clean_recipient else "no email address on record"
    db.insert(
        "notification_outbox",
        {
            "notice_id": notice_id,
            "shop_id": shop_id,
            "hire_id": hire_id,
            "booking_id": booking_id,
            "kind": kind,
            "recipient": clean_recipient,
            "subject": subject,
            "message": message,
            "state": state,
            "error": error,
            "provider_notice_id": None,
            "created_at": clock.now_utc(),
            "sent_at": None,
            "attempts": 0,
        },
    )
    return notice_id


def _reload(shop_id: str, notice_id: str) -> dict | None:
    return db_mod.one(db_mod.get_db(), "notification_outbox", {"shop_id": shop_id, "notice_id": notice_id})


def _state_from_notice(notice: dict | None) -> tuple[str, str | None]:
    if not isinstance(notice, dict):
        return "failed", "the notification service gave no answer"
    delivery = (notice.get("deliveries") or {}).get("email") or {}
    state = delivery.get("state")
    if state == "sent":
        return "sent", None
    if state == "failed":
        return "failed", delivery.get("why") or "the provider did not take the message"
    if state in ("waiting", "sending"):
        return "waiting", delivery.get("why")
    if state == "switched_off":
        return "failed", "the email channel was switched off"
    if notice.get("state") == "recorded":
        return "none", "no channel was chosen"
    return "waiting", delivery.get("why")


def attempt_send(shop_id: str, notice_id: str, timeout: float = 2.5) -> dict | None:
    """Try the one notice once; never sends a notice already sent."""
    lock = _notice_lock(notice_id)
    if not lock.acquire(blocking=False):
        return _reload(shop_id, notice_id)
    row = _reload(shop_id, notice_id)
    if row is None:
        lock.release()
        return None
    if row.get("state") == "sent" or not row.get("recipient"):
        lock.release()
        return row

    result: dict = {}

    def work() -> None:
        try:
            if row.get("provider_notice_id"):
                resp = run(
                    "notification",
                    input={
                        "action": "send_open",
                        "tenant_id": shop_id,
                        "notice_id": row["provider_notice_id"],
                    },
                )
                notices = resp.get("notices") if isinstance(resp, dict) else None
                notice = notices[0] if isinstance(notices, list) and notices else None
                state, error = _state_from_notice(notice)
            else:
                person = f"hire:{row.get('hire_id')}" if row.get("hire_id") else f"notice:{notice_id}"
                resp = run(
                    "notification",
                    input={
                        "action": "notify",
                        "tenant_id": shop_id,
                        "kind": row.get("kind") or "handout",
                        "person_id": person,
                        "channels": ["email"],
                        "to": row["recipient"],
                        "subject": row.get("subject") or "HireDesk notice",
                        "message": row.get("message") or "",
                    },
                )
                if isinstance(resp, dict) and resp.get("status") == "error":
                    state, error = "failed", str(resp.get("error") or "the notification service refused")
                else:
                    notices = resp.get("notices") if isinstance(resp, dict) else None
                    notice = notices[0] if isinstance(notices, list) and notices else None
                    if isinstance(notice, dict) and notice.get("notice_id"):
                        result["provider_notice_id"] = notice["notice_id"]
                    state, error = _state_from_notice(notice)
            result["state"], result["error"] = state, error
        except Exception as exc:  # noqa: BLE001 - a provider that refuses or is gone
            result["state"], result["error"] = "failed", f"{type(exc).__name__}: {exc}"[:500]
        try:
            values = {
                "state": result.get("state", "failed"),
                "error": result.get("error"),
                "attempts": int(row.get("attempts") or 0) + 1,
            }
            if result.get("state") == "sent":
                values["sent_at"] = clock.now_utc()
            if result.get("provider_notice_id"):
                values["provider_notice_id"] = result["provider_notice_id"]
            database = db_mod.get_db()
            database.update("notification_outbox", values, {"shop_id": shop_id, "notice_id": notice_id})
        except Exception:  # noqa: BLE001
            pass
        finally:
            lock.release()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout)
    return _reload(shop_id, notice_id) or row


def latest_state(db, shop_id: str, hire_id: str, kind: str | None = None) -> tuple[str, str | None]:
    where = {"shop_id": shop_id, "hire_id": hire_id}
    if kind:
        where["kind"] = kind
    rows = db.read("notification_outbox", where, order="-id", limit=1)
    if not rows:
        return "none", None
    return rows[0].get("state") or "none", rows[0].get("error")


def send_email_notice(shop_id: str, *, kind: str, to_email: str | None, subject: str, body: str, timeout: float = 2.0) -> dict:
    """Queue and try one transactional email (password reset, booking cancellation)."""
    database = db_mod.get_db()
    notice_id = queue_notice(
        database,
        shop_id=shop_id,
        kind=kind,
        message=body,
        subject=subject,
        recipient=to_email,
    )
    row = _reload(shop_id, notice_id)
    if not row or not row.get("recipient"):
        return row or {"state": "none", "error": "no email address on record"}
    result: dict = {}

    def work() -> None:
        try:
            resp = run(
                "email",
                input={"to": row["recipient"], "subject": subject, "body": body},
                action="send",
            )
            if isinstance(resp, dict) and (resp.get("sent") is True or resp.get("provider")):
                result["state"], result["error"] = "sent", None
            else:
                error = resp.get("error") if isinstance(resp, dict) else None
                result["state"], result["error"] = "failed", str(error or "the provider did not take the message")[:500]
        except Exception as exc:  # noqa: BLE001
            result["state"], result["error"] = "failed", str(exc)[:500]
        try:
            values = {
                "state": result.get("state", "failed"),
                "error": result.get("error"),
                "attempts": int(row.get("attempts") or 0) + 1,
            }
            if result.get("state") == "sent":
                values["sent_at"] = clock.now_utc()
            db_mod.get_db().update("notification_outbox", values, {"shop_id": shop_id, "notice_id": notice_id})
        except Exception:  # noqa: BLE001
            pass

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout)
    return _reload(shop_id, notice_id) or row


def hand_out_message(*, tool_number: str, due_date: str, deposit_amount: str, currency: str, link: str) -> tuple[str, str]:
    subject = f"Your tool {tool_number} has been handed out"
    body = (
        f"Tool {tool_number} has been handed out to you. Please return it by {due_date}. "
        f"The deposit of {deposit_amount} {currency} is recorded at the counter: "
        "HireDesk records deposits and does not hold or move money. "
        f"You can read your hire agreement here: {link}"
    )
    return subject, body


def public_document_link(token: str) -> str:
    return f"{config.public_url()}/public/documents/{token}"
