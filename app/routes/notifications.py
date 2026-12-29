"""Notifications: a person's notices and preferences, administrator notices, delivery dispatch."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends

from .. import db as dbmod
from .. import clock
from ..adapters import notification as notif_adapter
from ..errors import bad_value, require_fields, require_text
from ..security import Context, get_context, require_administrator
from ..services import audit_service, notification_service

router = APIRouter()


def _map_notice(notice: dict[str, Any]) -> dict[str, Any]:
    deliveries = notice.get("deliveries") or {}
    block_state = notice.get("state")
    delivery_states = [d.get("state") for d in deliveries.values()]
    if block_state == "sent" or "sent" in delivery_states:
        state = "sent"
    elif "sending" in delivery_states:
        state = "unsure"
    elif "failed" in delivery_states:
        state = "failed"
    else:
        state = "queued"
    return {
        "notice_id": notice.get("notice_id"),
        "kind": notice.get("kind"),
        "subject": notice.get("subject"),
        "message": notice.get("message"),
        "raised_at": notice.get("raised_at"),
        "read": bool(notice.get("read")),
        "state": state,
        "queued": state == "queued",
        "sent": state == "sent",
        "failed": state == "failed",
        "unsure": state == "unsure",
        "deliveries": deliveries,
    }


@router.get("/api/notifications")
def my_notifications(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    notif_adapter.ensure_default_email(ctx.site_team_id, ctx.user_id, ctx.email)
    result = notif_adapter.notices(ctx.site_team_id, ctx.user_id)
    if result.get("status") == "error":
        return {"notices": [], "count": 0, "error": result.get("error")}
    notices = [_map_notice(n) for n in (result.get("notices") or [])]
    return {"notices": notices, "count": len(notices)}


@router.put("/api/notifications/preferences")
def set_notification_preferences(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("email_enabled",))
    enabled = body.get("email_enabled")
    if not isinstance(enabled, bool):
        raise bad_value("email_enabled", "must be true or false")
    result = notif_adapter.set_preferences(
        ctx.site_team_id, ctx.user_id,
        preferences={"email": {"*": enabled}},
        addresses={"email": ctx.email},
    )
    if result.get("status") == "error":
        raise bad_value("email_enabled", str(result.get("error") or "preferences could not be saved"))
    return {
        "preferences": result.get("preferences") or {},
        "addresses": result.get("addresses") or {},
        "email_enabled": enabled,
    }


@router.post("/api/notices")
def send_notice(background_tasks: BackgroundTasks, body: dict[str, Any] = Body(...),
                ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_administrator(ctx)
    require_fields(body, ("subject", "message"))
    subject = require_text(body.get("subject"), "subject")
    message = require_text(body.get("message"), "message")
    db = dbmod.ensure_initialized()
    recipients = notification_service.recipients_team(db, ctx.site_team_id)
    count = 0
    for recipient in recipients:
        row_id = notification_service.queue_notice(db, ctx.site_team_id, "admin_notice", subject, message,
                                                   recipient, ctx.user_id)
        audit_service.log_event(ctx.site_team_id, ctx.user_id, "notice.queued", resource_type="notice",
                                resource_id=row_id, details={"recipient": recipient["user_id"], "kind": "admin_notice"})
        background_tasks.add_task(notification_service._background_dispatch, ctx.site_team_id, row_id)
        count += 1
    return {"queued": True, "recipients": count}


@router.post("/api/notifications/dispatch")
def dispatch_notifications(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    db = dbmod.ensure_initialized()
    counts = notification_service.dispatch_team(db, ctx.site_team_id)
    return {"sent": counts["sent"], "failed": counts["failed"], "unsure": counts["unsure"]}


@router.get("/api/notices")
def list_team_notices(ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_administrator(ctx)
    db = dbmod.ensure_initialized()
    sc = dbmod.scoped(db, ctx.site_team_id)
    rows = sc.read("notices", order="-id", limit=200)
    out = [{
        "notice_id": r["id"],
        "block_notice_id": r.get("notice_id"),
        "kind": r.get("kind"),
        "subject": r.get("subject"),
        "message": r.get("message"),
        "recipient_id": r.get("recipient_id"),
        "recipient_name": r.get("recipient_name"),
        "recipient_email": r.get("recipient_email"),
        "state": r.get("state"),
        "queued": r.get("state") == "queued",
        "sent": r.get("state") == "sent",
        "failed": r.get("state") == "failed",
        "unsure": r.get("state") == "unsure",
        "error": r.get("error"),
        "created_at": clock.iso_site(r.get("created_at")),
        "sent_at": clock.iso_site(r.get("sent_at")),
    } for r in rows]
    return {"notices": out, "count": len(out)}
