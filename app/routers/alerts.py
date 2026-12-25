from __future__ import annotations

from fastapi import APIRouter, Request

from app import schema
from app.errors import ApiError, as_whole, read_payload, require_fields, text_value, validate_fixed
from app.money import parse_period
from app.roles import require_role
from app.security import current_user
from app.audit_helpers import log_event
from app.adapters import database_adapter as db, notification_adapter
from app.services import alert_service
from app import worker as worker_module

router = APIRouter()

KINDS = [
    "work_order_assigned", "work_order_completed", "work_order_closed",
    "contractor_cover_registered", "contractor_cover_expiring", "contractor_cover_withdrawn",
    "low_stock", "budget_version_locked", "budget_overrun", "invoice_issued",
    "invoice_cancelled", "correction_recorded", "monthly_report_ready",
]


@router.post("/notifications")
async def send_notification(request: Request):
    user = current_user(request)
    require_role(user, "office_manager")
    data = await read_payload(request)
    require_fields(data, ["recipient_user_id", "kind", "subject", "message", "idempotency_key"])
    validate_fixed(data, "kind", KINDS)
    tenant = user["tenant_id"]
    key = text_value(data, "idempotency_key")
    with db.connect() as conn:
        cached = db.idempotency_get(conn, tenant, "POST /notifications", key)
    if cached is not None:
        return cached
    with db.connect() as conn:
        recipient = alert_service.recipient_for_user(conn, tenant, text_value(data, "recipient_user_id"))
    with db.transaction() as conn:
        row = notification_adapter.queue(
            conn, tenant,
            recipient_email=recipient["email"],
            recipient_user_id=recipient["id"],
            owner_id=recipient.get("owner_id"),
            kind=text_value(data, "kind"),
            subject=text_value(data, "subject"),
            body=str(data.get("message") or ""),
            idempotency_key=key,
        )
    # The notice is stored first; the request answers at once with the stored
    # state. Only the worker attempts delivery (it is woken for a prompt pass).
    response = {
        "notification_id": row["id"],
        "status": row["status"],
        "channel": row.get("channel"),
        "sent": False,
        "message_id": "",
        "message": "notice stored first; the worker delivers it to the held recipient and records sent, failed or unsure",
    }
    with db.transaction() as conn:
        if db.idempotency_get(conn, tenant, "POST /notifications", key) is None:
            db.idempotency_put(conn, tenant, "POST /notifications", key, response)
    worker_module.wake_worker()
    log_event(
        tenant, user["id"], "notification.queued", "notification", response["notification_id"],
        after=response, category="notification",
    )
    return response


@router.get("/notifications")
def list_notifications(request: Request):
    user = current_user(request)
    tenant = user["tenant_id"]
    with db.connect() as conn:
        rows = db.rows(conn.execute(schema.notifications.select().where(schema.notifications.c.tenant_id == tenant).order_by(schema.notifications.c.created_at.desc())))
    if user.get("role") not in ("office_manager", "reporting_manager"):
        contractor_email = None
        if user.get("role") == "contractor" and user.get("contractor_id"):
            with db.connect() as conn:
                contractor = db.first(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant, schema.contractors.c.id == user["contractor_id"])))
                contractor_email = (contractor or {}).get("contact_email")
        filtered = []
        for r in rows:
            if r.get("recipient_user_id") == user["id"]:
                filtered.append(r)
            elif (r.get("recipient_email") or "").lower() == (user.get("email") or "").lower():
                filtered.append(r)
            elif contractor_email and (r.get("recipient_email") or "").lower() == contractor_email.lower():
                filtered.append(r)
            elif user.get("role") == "owner" and user.get("owner_id") and r.get("owner_id") == user.get("owner_id"):
                filtered.append(r)
        rows = filtered
    notifications = [alert_service.notification_public(r) for r in rows]
    return {"notifications": notifications, "count": len(notifications), "message": "notices visible to the signed-in caller"}


@router.post("/alerts/run")
async def run_alerts(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["within_days", "period"])
    within_days = as_whole(data.get("within_days"), "within_days", minimum=0)
    period = text_value(data, "period")
    parse_period(period)
    alerts, raised = alert_service.evaluate_alerts(user["tenant_id"], within_days, period)
    public = [alert_service.notification_public(a) for a in alerts]
    log_event(
        user["tenant_id"], user["id"], "alerts.run", "notification", None,
        after={"within_days": within_days, "period": period, "alerts_raised": raised, "alert_ids": [a.get("id") for a in public]},
        category="notification",
    )
    return {
        "alerts_raised": raised,
        "alerts": public,
        "message": f"{raised} notice(s) raised to held recipients only and stored before delivery",
    }


@router.post("/worker/run")
def run_worker(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    result = alert_service.run_worker_cycle(user["tenant_id"])
    log_event(
        user["tenant_id"], user["id"], "worker.run", "notification", None,
        after=result, category="notification",
    )
    return {
        "alerts_raised": result["alerts_raised"],
        "notifications_sent": result["notifications_sent"],
        "message": "one deterministic worker cycle ran for this customer",
    }
