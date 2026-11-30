"""Booking, certification and case events fanned out as notifications.

READS: the event type, the requested channel and the recipient.
WRITES: the notification block for in-platform delivery; Google Calendar and
        SMS are declared placeholders with no attachable connector.
NEVER: claims a calendar entry or an SMS was delivered.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS
from app.placeholders import PLACEHOLDER_CONNECTORS, refusal_body

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "calendar_sync_and_sms_notifications"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["notification"]
BLOCK_DEFAULT_ACTIONS = {"notification": BLOCK_DEFAULT_ACTIONS.get("notification")}

EVENT_TOPICS = {
    "booking_created": "delivery.booking.created",
    "certification_decided": "delivery.certification.decided",
    "case_opened": "delivery.case.opened",
}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    event_type = str(data.get("event_type") or "").strip()
    channel = str(data.get("channel") or "calendar").strip().lower()
    if not event_type:
        return refusal("event_type is required", field="event_type", reason="missing_required")

    placeholder = channel in ("calendar", "sms")
    if placeholder:
        # The route answers the declared 503 before this handler runs. A
        # direct caller still gets a truthful, clearly marked placeholder
        # answer: nothing was delivered and no rail is claimed.
        record = {
            "reference": data.get("reference"),
            "status": data.get("status"),
            "event_type": event_type,
            "channel": channel,
            "recipient": data.get("recipient"),
            "message": data.get("message"),
        }
        return success(
            record,
            result={
                "delivered": False,
                "placeholder": True,
                "error_kind": "unavailable",
                "connectors": [
                    item["connector"]
                    for item in PLACEHOLDER_CONNECTORS.get(CAPABILITY_ID, [])
                    if item["connector"] in ("google_calendar_sync", "sms_gateway_twilio")
                ],
                "settings": [
                    item["setting"]
                    for item in PLACEHOLDER_CONNECTORS.get(CAPABILITY_ID, [])
                    if item["connector"] in ("google_calendar_sync", "sms_gateway_twilio")
                ],
                "note": "Google Calendar and SMS have no attachable connector in this build",
            },
        )

    topic = EVENT_TOPICS.get(event_type, "delivery.event")
    message = str(data.get("message") or topic)
    ok, delivered = block_call(
        "notification",
        {
            "channel": "mcp",
            "block": "audit",
            "payload": {
                "action": "log",
                "event": topic,
                "resource_type": "notification",
                "resource_id": str(data.get("reference") or event_type),
            },
            "params": {"action": "log"},
            "message": message,
        },
        action="send",
    )
    if not ok:
        return refusal("notification fan-out failed: " + block_error(delivered), block="notification")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "event_type": event_type,
        "channel": channel,
        "recipient": data.get("recipient"),
        "message": message,
        "topic": topic,
    }
    return success(
        record,
        result={
            "delivered": delivered,
            "topic": topic,
            "calendar_sync": "declared placeholder (GOOGLE_CALENDAR_SYNC_CREDENTIALS)",
            "sms": "declared placeholder (SMS_GATEWAY_TWILIO_CREDENTIALS)",
        },
    )
