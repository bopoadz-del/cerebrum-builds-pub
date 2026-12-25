"""Notices stored first, then delivered; state is always the provider's real state."""
from __future__ import annotations

from typing import Any
import threading

from app import schema
from app.errors import ApiError
from app.adapters import database_adapter as db, email_adapter

_SEND_LOCK = threading.RLock()


def _row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def queue(
    conn,
    tenant_id: str,
    *,
    recipient_email: str,
    recipient_user_id: str | None = None,
    owner_id: str | None = None,
    kind: str,
    subject: str,
    body: str,
    dedupe_key: str | None = None,
    idempotency_key: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if dedupe_key:
        existing = db.first(
            conn.execute(
                schema.notifications.select().where(
                    schema.notifications.c.tenant_id == tenant_id,
                    schema.notifications.c.dedupe_key == dedupe_key,
                )
            )
        )
        if existing:
            return dict(existing)
    row = {
        "id": db.new_id("notif"),
        "tenant_id": tenant_id,
        "recipient_user_id": recipient_user_id,
        "recipient_email": recipient_email,
        "owner_id": owner_id,
        "kind": kind,
        "subject": subject,
        "body": body,
        "attachments_json": db.json_dumps(attachments or []),
        "channel": email_adapter.provider_name(),
        "status": "queued",
        "sent": False,
        "message_id": "",
        "error": "",
        "attempts": 0,
        "dedupe_key": dedupe_key,
        "idempotency_key": idempotency_key,
        "created_at": db.now_iso(),
        "updated_at": db.now_iso(),
        "sent_at": None,
    }
    conn.execute(schema.notifications.insert().values(**row))
    return row


def get(conn, tenant_id: str, notification_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.notifications.select().where(
                schema.notifications.c.tenant_id == tenant_id,
                schema.notifications.c.id == notification_id,
            )
        )
    )
    return _row(row)


def send_one(notification_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    with _SEND_LOCK:
        return _send_one_locked(notification_id, tenant_id)


def _send_one_locked(notification_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    with db.connect() as conn:
        stmt = schema.notifications.select().where(schema.notifications.c.id == notification_id)
        if tenant_id:
            stmt = stmt.where(schema.notifications.c.tenant_id == tenant_id)
        row = db.first(conn.execute(stmt))
    if row is None:
        return None
    if row.get("sent"):
        return row
    attachments = db.json_loads(row.get("attachments_json"), []) or []
    delivery = email_adapter.send_email(row["recipient_email"], row["subject"], row["body"], attachments=attachments)
    now = db.now_iso()
    if delivery.get("sent"):
        status = "sent"
    else:
        error_text = str(delivery.get("error") or "").lower()
        # A timeout or a dropped connection after the message was handed over may
        # still have been accepted: keep it open as "unsure" so it is tried again.
        if any(marker in error_text for marker in ("timeout", "timed out", "connection reset", "broken pipe", "remote end closed")):
            status = "unsure"
        else:
            status = "failed"
    values = {
        "status": status,
        "sent": bool(delivery.get("sent")),
        "message_id": delivery.get("message_id") or "",
        "error": delivery.get("error") or "",
        "channel": delivery.get("channel") or row.get("channel") or "unconfigured",
        "attempts": int(row.get("attempts") or 0) + 1,
        "updated_at": now,
        "sent_at": now if delivery.get("sent") else row.get("sent_at"),
    }
    with db.transaction() as conn:
        conn.execute(
            schema.notifications.update()
            .where(schema.notifications.c.id == notification_id)
            .values(**values)
        )
        fresh = db.first(conn.execute(schema.notifications.select().where(schema.notifications.c.id == notification_id)))
        if fresh and str(fresh.get("dedupe_key") or "").startswith("monthly_report_ready:"):
            report_id = str(fresh["dedupe_key"]).split(":")[1]
            conn.execute(
                schema.reports.update()
                .where(schema.reports.c.id == report_id, schema.reports.c.tenant_id == fresh["tenant_id"])
                .values(email_status=values["status"], email_error=values["error"] or None)
            )
    return dict(fresh) if fresh else None


def open_notifications(limit: int = 100, tenant_id: str | None = None) -> list[dict[str, Any]]:
    stmt = schema.notifications.select().where(
        schema.notifications.c.sent.is_(False),
        schema.notifications.c.status.in_(("queued", "failed", "unsure")),
    )
    if tenant_id:
        stmt = stmt.where(schema.notifications.c.tenant_id == tenant_id)
    with db.connect() as conn:
        found = db.rows(conn.execute(stmt.order_by(schema.notifications.c.created_at).limit(limit)))
    return found


def send_open(limit: int = 100, tenant_id: str | None = None) -> list[dict[str, Any]]:
    sent_rows: list[dict[str, Any]] = []
    for row in open_notifications(limit, tenant_id):
        fresh = send_one(row["id"], row["tenant_id"])
        if fresh and fresh.get("sent"):
            sent_rows.append(fresh)
    return sent_rows
