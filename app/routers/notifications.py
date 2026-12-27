"""Notification routes: administrator notice, own notices, retry open notices and channel preferences."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core import roles
from app.core.auth import Principal, get_principal, require_permission
from app.services import notifications_service

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Kind = Literal[
    "admin_message",
    "inspection_refused",
    "removal_waiting",
    "break_below_strength",
    "ncr_raised",
    "ncr_closed",
    "password_reset",
]
Channel = Literal["smtp", "email", "webhook", "slack"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class NotifyBody(_Model):
    recipient_id: RequiredText
    kind: Kind
    message: RequiredText
    subject: RequiredText


class PreferencesBody(_Model):
    channel: Channel
    enabled: bool


@router.post("/notify")
def notify(body: NotifyBody, principal: Principal = Depends(get_principal)) -> dict:
    result = notifications_service.send_admin_notice(
        principal,
        body.recipient_id,
        body.kind,
        body.subject,
        body.message,
    )
    return {
        "notice_id": result.get("notice_id"),
        "recipient_id": body.recipient_id,
        "status": result.get("status"),
        "channel": result.get("channel"),
    }


@router.get("")
def list_notices(principal: Principal = Depends(get_principal)) -> dict:
    require_permission(principal, roles.NOTIFICATION_OWN)
    return notifications_service.list_my_notices(principal.customer_id, principal.user_id)


@router.post("/send-open")
def send_open(principal: Principal = Depends(get_principal)) -> dict:
    require_permission(principal, roles.NOTIFICATION_OWN)
    return notifications_service.retry_open(principal.customer_id)


@router.post("/preferences")
def set_preferences(body: PreferencesBody, principal: Principal = Depends(get_principal)) -> dict:
    require_permission(principal, roles.NOTIFICATION_OWN)
    result = notifications_service.switch_preference(
        principal.customer_id,
        principal.user_id,
        body.channel,
        body.enabled,
    )
    return {
        "channel": result.get("channel"),
        "enabled": result.get("enabled"),
        "preferences": result.get("preferences") or {},
    }
