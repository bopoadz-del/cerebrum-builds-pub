"""Held-recipient notices: resolve people the product already holds, queue first, deliver second."""
from __future__ import annotations

from typing import Any

from app import config, schema
from app.errors import ApiError
from app.adapters import database_adapter as db
from app.adapters import notification_adapter


def _profile_dict(row: dict[str, Any]) -> dict[str, Any]:
    return dict(row)


def office_recipients(conn, tenant_id: str) -> list[dict[str, Any]]:
    rows = db.rows(
        conn.execute(
            schema.user_profiles.select().where(
                schema.user_profiles.c.tenant_id == tenant_id,
                schema.user_profiles.c.role.in_(("office_manager", "reporting_manager")),
                schema.user_profiles.c.blocked.is_(False),
            ).order_by(schema.user_profiles.c.created_at)
        )
    )
    preferred = (config.office_alert_email() or "").strip().lower()
    if preferred:
        matched = [r for r in rows if (r.get("email") or "").lower() == preferred and r.get("role") == "office_manager"]
        if matched:
            return matched[:1]
        matched_any = [r for r in rows if (r.get("email") or "").lower() == preferred]
        if matched_any:
            return matched_any[:1]
    managers = [r for r in rows if r.get("role") == "office_manager"]
    return managers[:1] if managers else rows[:1]


def recipient_for_user(conn, tenant_id: str, user_id: str) -> dict[str, Any]:
    row = db.first(
        conn.execute(
            schema.user_profiles.select().where(
                schema.user_profiles.c.tenant_id == tenant_id,
                schema.user_profiles.c.id == user_id,
            )
        )
    )
    if row is None:
        raise ApiError(404, "recipient user not found")
    return dict(row)


def owner_recipients(conn, tenant_id: str, owner_id: str) -> list[dict[str, Any]]:
    owner = db.first(
        conn.execute(
            schema.owners.select().where(
                schema.owners.c.tenant_id == tenant_id,
                schema.owners.c.id == owner_id,
            )
        )
    )
    if owner is None:
        raise ApiError(404, "owner not found")
    users = db.rows(
        conn.execute(
            schema.user_profiles.select().where(
                schema.user_profiles.c.tenant_id == tenant_id,
                schema.user_profiles.c.owner_id == owner_id,
                schema.user_profiles.c.role == "owner",
                schema.user_profiles.c.blocked.is_(False),
            ).order_by(schema.user_profiles.c.created_at)
        )
    )
    # The owner register holds the contact e-mail the platform writes to.
    holder_id = users[0]["id"] if users else None
    return [{"id": holder_id, "email": owner["contact_email"], "owner_id": owner_id, "role": "owner", "name": owner["name"]}]


def contractor_recipients(conn, tenant_id: str, contractor_id: str) -> list[dict[str, Any]]:
    contractor = db.first(
        conn.execute(
            schema.contractors.select().where(
                schema.contractors.c.tenant_id == tenant_id,
                schema.contractors.c.id == contractor_id,
            )
        )
    )
    if contractor is None:
        raise ApiError(404, "contractor not found")
    users = db.rows(
        conn.execute(
            schema.user_profiles.select().where(
                schema.user_profiles.c.tenant_id == tenant_id,
                schema.user_profiles.c.contractor_id == contractor_id,
                schema.user_profiles.c.role == "contractor",
                schema.user_profiles.c.blocked.is_(False),
            ).order_by(schema.user_profiles.c.created_at)
        )
    )
    holder_id = users[0]["id"] if users else None
    return [{"id": holder_id, "email": contractor["contact_email"], "owner_id": None, "contractor_id": contractor_id, "role": "contractor", "name": contractor["name"]}]


def queue_to_user(
    conn,
    tenant_id: str,
    user: dict[str, Any],
    *,
    kind: str,
    subject: str,
    body: str,
    dedupe_key: str | None = None,
    idempotency_key: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return notification_adapter.queue(
        conn,
        tenant_id,
        recipient_email=user["email"],
        recipient_user_id=user.get("id"),
        owner_id=user.get("owner_id"),
        kind=kind,
        subject=subject,
        body=body,
        dedupe_key=dedupe_key,
        idempotency_key=idempotency_key,
        attachments=attachments,
    )


def queue_to_owner(
    conn,
    tenant_id: str,
    owner_id: str,
    *,
    kind: str,
    subject: str,
    body: str,
    dedupe_key: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    out = []
    for idx, recipient in enumerate(owner_recipients(conn, tenant_id, owner_id)):
        key = f"{dedupe_key}:{idx}" if dedupe_key else None
        out.append(notification_adapter.queue(
            conn,
            tenant_id,
            recipient_email=recipient["email"],
            recipient_user_id=recipient.get("id"),
            owner_id=owner_id,
            kind=kind,
            subject=subject,
            body=body,
            dedupe_key=key,
            attachments=attachments,
        ))
    return out


def queue_to_contractor(
    conn,
    tenant_id: str,
    contractor_id: str,
    *,
    kind: str,
    subject: str,
    body: str,
    dedupe_key: str | None = None,
) -> list[dict[str, Any]]:
    out = []
    for idx, recipient in enumerate(contractor_recipients(conn, tenant_id, contractor_id)):
        key = f"{dedupe_key}:{idx}" if dedupe_key else None
        out.append(notification_adapter.queue(
            conn,
            tenant_id,
            recipient_email=recipient["email"],
            recipient_user_id=recipient.get("id"),
            owner_id=None,
            kind=kind,
            subject=subject,
            body=body,
            dedupe_key=key,
        ))
    return out


def queue_to_office(
    conn,
    tenant_id: str,
    *,
    kind: str,
    subject: str,
    body: str,
    dedupe_key: str | None = None,
) -> list[dict[str, Any]]:
    out = []
    for idx, recipient in enumerate(office_recipients(conn, tenant_id)):
        key = f"{dedupe_key}:{idx}" if dedupe_key else None
        out.append(notification_adapter.queue(
            conn,
            tenant_id,
            recipient_email=recipient["email"],
            recipient_user_id=recipient.get("id"),
            owner_id=None,
            kind=kind,
            subject=subject,
            body=body,
            dedupe_key=key,
        ))
    return out


def deliver(notification_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    return notification_adapter.send_one(notification_id, tenant_id)


def send_open(tenant_id: str | None = None) -> list[dict[str, Any]]:
    return notification_adapter.send_open(tenant_id=tenant_id)


def notification_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "recipient_user_id": row.get("recipient_user_id"),
        "recipient_email": row.get("recipient_email"),
        "kind": row["kind"],
        "subject": row["subject"],
        "body": row.get("body"),
        "channel": row.get("channel"),
        "status": row.get("status"),
        "sent": bool(row.get("sent")),
        "message_id": row.get("message_id"),
        "error": row.get("error"),
        "attempts": int(row.get("attempts") or 0),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "sent_at": row.get("sent_at"),
        "owner_id": row.get("owner_id"),
    }


def _dedupe_keys(conn, tenant_id: str) -> set[str]:
    rows = db.rows(conn.execute(schema.notifications.select().where(schema.notifications.c.tenant_id == tenant_id)))
    return {r["dedupe_key"] for r in rows if r.get("dedupe_key")}


def evaluate_alerts(tenant_id: str, within_days: int, period: str) -> tuple[list[dict[str, Any]], int]:
    """Evaluate cover-expiry, low-stock and budget-overrun alerts for one tenant."""
    from app.adapters import cover_adapter
    from app.services import stock_service, budget_service
    from app.money import business_today, parse_period
    parse_period(period)
    if within_days < 0:
        raise ApiError(422, "within_days must be 0 or more", field="within_days")
    day = business_today()
    new_notifications: list[dict[str, Any]] = []
    with db.transaction() as conn:
        existing = _dedupe_keys(conn, tenant_id)
        covers = cover_adapter.running_out(conn, tenant_id, day, within_days, None)
        contractors = {c["id"]: c for c in db.rows(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant_id)))}
        for cover in covers:
            status = cover_adapter.cover_status(cover, day)
            if status in ("withdrawn", "expired"):
                continue
            contractor = contractors.get(cover["contractor_id"], {})
            base = f"contractor_cover_expiring:{cover['id']}:{cover['valid_to']}"
            subject = f"Contractor cover running out: {contractor.get('name', cover['contractor_id'])} - {cover['kind']}"
            body = (
                f"Cover {cover['kind']} ({cover['number']}) for {contractor.get('name', cover['contractor_id'])} "
                f"runs out on {cover['valid_to']} ({cover['days_left']} day(s) from {day.isoformat()})."
            )
            office_keys = [f"{base}:office:{i}" for i in range(len(office_recipients(conn, tenant_id)))]
            if any(k not in existing for k in office_keys):
                rows = queue_to_office(conn, tenant_id, kind="contractor_cover_expiring", subject=subject, body=body, dedupe_key=f"{base}:office")
                for r in rows:
                    if r.get("dedupe_key") not in existing:
                        new_notifications.append(r)
                        existing.add(r.get("dedupe_key"))
            contractor_keys = [f"{base}:contractor:{i}" for i in range(len(contractor_recipients(conn, tenant_id, cover["contractor_id"])))]
            if any(k not in existing for k in contractor_keys):
                rows = queue_to_contractor(conn, tenant_id, cover["contractor_id"], kind="contractor_cover_expiring", subject=subject, body=body, dedupe_key=f"{base}:contractor")
                for r in rows:
                    if r.get("dedupe_key") not in existing:
                        new_notifications.append(r)
                        existing.add(r.get("dedupe_key"))
        before_budget = _dedupe_keys(conn, tenant_id)
        over, raised = budget_service.raise_overrun_alerts(conn, tenant_id, period, 0.0)
        after_budget = _dedupe_keys(conn, tenant_id)
        if after_budget - before_budget:
            rows = db.rows(conn.execute(schema.notifications.select().where(schema.notifications.c.tenant_id == tenant_id, schema.notifications.c.kind == "budget_overrun")))
            for r in rows:
                if r.get("dedupe_key") in (after_budget - before_budget):
                    new_notifications.append(r)
    low_rows = stock_service.check_low_stock(tenant_id)
    new_notifications.extend(low_rows)
    return new_notifications, len(new_notifications)


def run_worker_cycle(tenant_id: str | None = None) -> dict[str, Any]:
    """One deterministic pass: due alerts, then retry open notices without resending sent ones."""
    from app.money import current_period
    if tenant_id:
        _alerts, raised = evaluate_alerts(tenant_id, 30, current_period())
        sent = send_open(tenant_id=tenant_id)
        return {"alerts_raised": raised, "notifications_sent": len(sent)}
    with db.connect() as conn:
        tenants = [t["id"] for t in db.rows(conn.execute(schema.tenants.select()))]
    raised_total = 0
    for tid in tenants:
        try:
            _alerts, raised = evaluate_alerts(tid, 30, current_period())
            raised_total += raised
        except Exception:  # noqa: BLE001
            continue
    sent = send_open()
    return {"alerts_raised": raised_total, "notifications_sent": len(sent)}
