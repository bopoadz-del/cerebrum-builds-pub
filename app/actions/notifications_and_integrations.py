"""Notifications and integrations capability.

Every booking event produces three artefacts from one place:

* the customer-facing notification, composed per event and per channel --
  the email body and the SMS body are different on purpose, because a
  subject line and a paragraph do not fit in 160 characters;
* a Google Calendar sync plan for the events that belong on a calendar;
* a Google Drive storage plan naming the document and the attachments that
  belong with the booking.

The bound ``notification`` block (``outbox``) is asked for the delivery
outbox, so the platform records *what would leave the process* without ever
claiming a message was delivered. The Google Calendar, Google Drive and SMS
gateway credentials are declared operator placeholders: the plans name the
exact setting each one needs rather than pretending the integration is live.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Tuple

from app import money, placeholders
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "notifications_and_integrations"
ENTITY = "notifications_and_integrations"

BLOCK_IDS = ["notification"]
BLOCK_DEFAULT_ACTIONS = {"notification": "outbox"}

VALID_CHANNELS: Tuple[str, ...] = ("email", "sms")
DEFAULT_CHANNEL = "email"
DEFAULT_EVENT_TYPE = "booking_confirmation"
DEFAULT_REFERENCE = "record"
DEFAULT_STATUS = "open"

#: South-east Queensland is UTC+10:00 all year: no daylight saving.
CALENDAR_TIMEZONE = "Australia/Brisbane"
CALENDAR_OFFSET = "+10:00"
CALENDAR_ID = "primary"
DEFAULT_VISIT_MINUTES = 60
CALENDAR_EVENTS: Tuple[str, ...] = (
    "booking_confirmation",
    "job_acceptance",
    "reminder",
    "completion_request",
)

DRIVE_ROOT = "bookings"
DRIVE_MIME_TYPE = "application/pdf"

#: One entry per lifecycle event: subject, email body, SMS body, attachment.
EVENTS: Dict[str, Dict[str, Any]] = {
    "booking_confirmation": {
        "subject": "Booking {reference} is confirmed",
        "email": (
            "Hello,\n\n"
            "Your booking {reference} for {service_name} is confirmed for "
            "{booking_date} at {slot} in {suburb}.\n\n"
            "We are holding {currency} {amount} of the agreed price in escrow. "
            "The money is only released to the contractor after you confirm the "
            "work is complete.\n\n"
            "You can change or cancel this booking until it is accepted.\n"
        ),
        "sms": (
            "{reference} confirmed: {service_name} {booking_date} {slot} "
            "{suburb}. {currency}{amount} held in escrow. Reply YES to confirm "
            "the details are right."
        ),
        "attachment": "booking-confirmation-{reference}.pdf",
        "calendar": True,
    },
    "job_acceptance": {
        "subject": "A contractor accepted booking {reference}",
        "email": (
            "Hello,\n\n"
            "A contractor has accepted booking {reference} ({service_name}) in "
            "{suburb}. The visit is scheduled for {booking_date} at {slot}.\n\n"
            "Escrow of {currency} {amount} is unchanged and still held for you "
            "until completion.\n"
        ),
        "sms": (
            "{reference} accepted by your contractor. {service_name} "
            "{booking_date} {slot} {suburb}. We will remind you the day before."
        ),
        "attachment": "job-acceptance-{reference}.pdf",
        "calendar": True,
    },
    "reminder": {
        "subject": "Reminder: {reference} is due on {booking_date}",
        "email": (
            "Hello,\n\n"
            "Reminder: {service_name} for booking {reference} is booked for "
            "{booking_date} at {slot} in {suburb}.\n\n"
            "Please leave access instructions with your contractor. Escrow of "
            "{currency} {amount} covers this visit.\n"
        ),
        "sms": (
            "Reminder: {reference} {service_name} {booking_date} {slot} "
            "{suburb}. Please have access ready for the contractor."
        ),
        "attachment": "visit-checklist-{reference}.pdf",
        "calendar": True,
    },
    "completion_request": {
        "subject": "Confirm the work for {reference}",
        "email": (
            "Hello,\n\n"
            "Your contractor has marked {reference} ({service_name} in "
            "{suburb}) as complete.\n\n"
            "Confirm the work and we release {currency} {amount} from escrow to "
            "the contractor. If something is wrong, open a dispute instead and "
            "the money stays held until an officer decides.\n"
        ),
        "sms": (
            "{reference} marked complete. Confirm to release {currency}{amount} "
            "from escrow, or open a dispute if the work is not done."
        ),
        "attachment": "completion-report-{reference}.pdf",
        "calendar": True,
    },
    "escrow_release": {
        "subject": "Escrow released for {reference}",
        "email": (
            "Hello,\n\n"
            "Escrow of {currency} {amount} for booking {reference} "
            "({service_name}) has been released to your contractor. The "
            "platform commission is deducted at settlement.\n\n"
            "Thank you for using the platform.\n"
        ),
        "sms": (
            "{reference}: {currency}{amount} escrow released to your "
            "contractor. Receipt is in your document folder."
        ),
        "attachment": "settlement-statement-{reference}.pdf",
        "calendar": False,
    },
    "dispute_opened": {
        "subject": "Dispute opened on {reference}",
        "email": (
            "Hello,\n\n"
            "A dispute has been opened on booking {reference} "
            "({service_name} in {suburb}).\n\n"
            "Escrow of {currency} {amount} is held and no release will happen "
            "until a platform officer decides. Please upload photographs and "
            "documents that support your case; the case file needs them to be "
            "decided.\n"
        ),
        "sms": (
            "{reference}: dispute opened ({service_name}). Escrow "
            "{currency}{amount} is held pending a decision. Upload evidence in "
            "the app."
        ),
        "attachment": "dispute-form-{reference}.pdf",
        "calendar": False,
    },
    "dispute_decided": {
        "subject": "Dispute decision for {reference}",
        "email": (
            "Hello,\n\n"
            "A platform officer has decided the dispute on {reference}: "
            "{decision}.\n\n"
            "Escrow of {currency} {amount} has been settled according to that "
            "decision and the decision record is attached to this booking.\n"
        ),
        "sms": (
            "{reference}: dispute decided ({decision}). Escrow "
            "{currency}{amount} settled. Full reasoning is in your documents."
        ),
        "attachment": "dispute-decision-{reference}.pdf",
        "calendar": False,
    },
    "document_expiry": {
        "subject": "Compliance document expiring for {reference}",
        "email": (
            "Hello,\n\n"
            "A compliance document on your profile ({reference}) expires on "
            "{expiry_date}.\n\n"
            "Upload a current certificate before that date. Work cannot be "
            "dispatched to a contractor whose certification has expired.\n"
        ),
        "sms": (
            "{reference}: compliance document expires {expiry_date}. Upload a "
            "renewed copy to keep receiving jobs."
        ),
        "attachment": "compliance-certificate-{reference}.pdf",
        "calendar": False,
    },
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^\+?\d[\d\s()-]{5,}$")
_CLOCK_RE = re.compile(r"^\s*(\d{1,2}):?(\d{2})?\s*(am|pm)?", re.IGNORECASE)


# --------------------------------------------------------------------- helpers
def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(0 if value is None or value == "" else value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("%s: must be a number, got %r" % (field, value))


def _clock_minutes(value: str) -> int:
    match = _CLOCK_RE.match(value or "")
    if not match:
        return 0
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if meridiem == "pm" and hour != 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return 0
    return hour * 60 + minute


def _clock_text(minutes: int) -> str:
    minutes = max(0, min(minutes, 24 * 60 - 1))
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def _attachments(value: Any) -> List[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        items = [str(item) for item in value]
    else:
        items = [str(value)]
    out: List[str] = []
    for chunk in items:
        for piece in chunk.replace("\n", ",").replace(";", ",").split(","):
            name = piece.strip()
            if name and name not in out:
                out.append(name)
    return out


def _safe_name(value: str) -> str:
    """A path-safe name derived from the record reference."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip()).strip("-")
    return cleaned or DEFAULT_REFERENCE


def _call(block_id: str, payload: Dict[str, Any], action: str) -> Dict[str, Any]:
    """Run one bound block. A refusal or a raise is returned, never absorbed."""
    try:
        result = execute(block_id, payload, action=action)
    except Exception as exc:  # noqa: BLE001 - a block refusal is data
        detail = str(exc).strip() or type(exc).__name__
        return {"failed": True, "error": "%s: %s" % (block_id, detail[:300])}
    if not isinstance(result, dict):
        return {"failed": True, "error": "%s: block returned no result" % block_id}
    if result.get("ok") is False:
        return {"failed": True, "error": "%s: %s" % (block_id, _text(result.get("error"), "refused"))}
    if str(result.get("status") or "").lower() == "error":
        return {"failed": True, "error": "%s: %s" % (block_id, _text(result.get("error"), "error status"))}
    return {"failed": False, "result": result}


# --------------------------------------------------------------------- handler
def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})

    reference = _text(data.get("reference"), DEFAULT_REFERENCE)
    status = _text(data.get("status"), DEFAULT_STATUS)

    requested_event = _text(data.get("event_type") or data.get("event"), DEFAULT_EVENT_TYPE)
    event_fallback = None
    if requested_event not in EVENTS:
        # An unlisted event has no declared template. Use the declared default
        # template and record the substitution rather than refusing a
        # notification whose recipient and channel are usable.
        event_fallback = {
            "requested_event_type": requested_event,
            "used_event_type": DEFAULT_EVENT_TYPE,
            "reason": "unrecognised event type; declared default template used",
        }
    event_type = requested_event if requested_event in EVENTS else DEFAULT_EVENT_TYPE
    template = EVENTS[event_type]

    # ---- channel and recipient ---------------------------------------------
    channel = _text(data.get("channel"), DEFAULT_CHANNEL).lower()
    if channel not in VALID_CHANNELS:
        return {
            "ok": False,
            "error": "channel: must be one of %s, got %r" % (", ".join(VALID_CHANNELS), channel),
        }

    recipient = _text(data.get("recipient") or data.get("to"), "")
    if not recipient:
        # The record reference is the routing key when the caller names nobody:
        # never invent an address the customer did not give us.
        recipient = reference
    if not recipient:
        return {"ok": False, "error": "recipient: a non-empty recipient is required"}

    # ---- money -------------------------------------------------------------
    try:
        amount = money.quantize(_decimal(data.get("amount_aud"), "amount_aud"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if amount < 0:
        return {"ok": False, "error": "amount_aud: must not be negative, got %s" % amount}
    currency = money.currency()

    # ---- compose -----------------------------------------------------------
    fields = {
        "reference": reference,
        "service_name": _text(data.get("service_name"), "your booked service"),
        "suburb": _text(data.get("suburb"), "your suburb"),
        "booking_date": _text(data.get("booking_date") or data.get("date"), "the booked date"),
        "slot": _text(data.get("slot"), "the booked time"),
        "amount": str(amount),
        "currency": currency,
        "decision": _text(data.get("decision") or data.get("officer_decision"), "pending decision"),
        "expiry_date": _text(data.get("expiry_date") or data.get("expires_on"), "the expiry date"),
        "recipient": recipient,
    }

    email_subject = _text(data.get("subject"), template["subject"].format(**fields))
    email_body = _text(data.get("email_body") or data.get("body"), template["email"].format(**fields))
    sms_body = template["sms"].format(**fields)
    supplied_message = _text(data.get("message"), "")

    subject = email_subject
    if channel == "sms":
        # An SMS has no subject line; the body carries the whole message.
        message = supplied_message or sms_body
    else:
        message = supplied_message or "%s\n\n%s" % (email_subject, email_body)

    recipient_format_ok = bool(
        _EMAIL_RE.match(recipient) if channel == "email" else _PHONE_RE.match(recipient)
    )

    # ---- bound block: the delivery outbox ----------------------------------
    block = _call(
        "notification",
        {
            "channel": channel,
            "to": recipient,
            "subject": subject,
            "message": message,
        },
        BLOCK_DEFAULT_ACTIONS["notification"],
    )
    if block["failed"]:
        return {"ok": False, "error": block["error"]}
    delivery = block["result"]

    # ---- integration plans -------------------------------------------------
    settings = placeholders.settings_for(CAPABILITY_ID)
    calendar_setting = next((name for name in settings if "CALENDAR" in name), "GOOGLE_CALENDAR_SYNC")
    drive_setting = next((name for name in settings if "DRIVE" in name), "GOOGLE_DRIVE_STORAGE")
    sms_setting = next((name for name in settings if "SMS" in name), "SMS_GATEWAY")

    raw_date = _text(data.get("booking_date") or data.get("date"), "")
    raw_slot = _text(data.get("slot"), "")
    calendar_wanted = _truthy(data.get("calendar_sync")) or (
        bool(template["calendar"]) and bool(raw_date)
    )
    start_minutes = _clock_minutes(raw_slot)
    slot_parts = [piece.strip() for piece in raw_slot.split("-") if piece.strip()]
    if len(slot_parts) > 1:
        end_minutes = _clock_minutes(slot_parts[-1])
    else:
        end_minutes = start_minutes + DEFAULT_VISIT_MINUTES
    if end_minutes <= start_minutes:
        end_minutes = start_minutes + DEFAULT_VISIT_MINUTES

    calendar_plan = {
        "provider": "google_calendar",
        "enabled": bool(calendar_wanted),
        "status": "planned" if calendar_wanted else "not_required",
        "credentials_setting": calendar_setting,
        "credentials_live": False,
        "calendar_id": CALENDAR_ID,
        "timezone": CALENDAR_TIMEZONE,
        "dedupe_key": "%s:%s" % (event_type, reference),
        "summary": subject,
        "description": (email_body if channel == "email" else sms_body).strip(),
        "start": "%sT%s:00%s" % (raw_date, _clock_text(start_minutes), CALENDAR_OFFSET) if raw_date else "",
        "end": "%sT%s:00%s" % (raw_date, _clock_text(end_minutes), CALENDAR_OFFSET) if raw_date else "",
        "attendees": [recipient] if channel == "email" and recipient_format_ok else [],
        "reminder": {"method": "popup", "minutes_before": DEFAULT_VISIT_MINUTES},
    }
    if calendar_wanted and not raw_date:
        calendar_plan["enabled"] = False
        calendar_plan["status"] = "blocked"
        calendar_plan["blocked_reason"] = "no booking_date supplied to place on the calendar"

    document_name = "%s-%s%s" % (
        event_type.replace("_", "-"),
        _safe_name(reference),
        "." + DRIVE_MIME_TYPE.split("/")[-1],
    )
    attachments = [template["attachment"].format(**fields)]
    for extra in _attachments(data.get("attachments")):
        if extra not in attachments:
            attachments.append(extra)
    drive_plan = {
        "provider": "google_drive",
        "enabled": True,
        "status": "planned",
        "credentials_setting": drive_setting,
        "credentials_live": False,
        "folder": "%s/%s" % (DRIVE_ROOT, _safe_name(reference)),
        "document_name": document_name,
        "mime_type": DRIVE_MIME_TYPE,
        "attachments": attachments,
        "attachment_count": len(attachments),
        "shared_with": [recipient],
    }

    record = {
        "reference": reference,
        "status": status,
        "event_type": event_type,
        "event_fallback": event_fallback,
        "channel": channel,
        "recipient": recipient,
        "subject": subject,
        "message": message,
        "calendar_sync": bool(calendar_plan["enabled"]),
        "drive_document_id": "drive:%s/%s" % (_safe_name(reference), document_name),
        # ---- computed domain fields ----
        "currency": currency,
        "amount_aud": float(amount),
        "amount_exact": str(amount),
        "email_subject": email_subject,
        "email_body": email_body,
        "sms_body": sms_body,
        "channel_bodies": {"email": email_body, "sms": sms_body},
        "recipient_format_ok": recipient_format_ok,
        "body_length": len(message),
        "sms_length": len(sms_body),
        "calendar_plan": calendar_plan,
        "drive_plan": drive_plan,
        "placeholder_settings": settings,
        "notification_gateway": sms_setting if channel == "sms" else "notification_outbox",
        "delivery": {
            "block": "notification",
            "action": BLOCK_DEFAULT_ACTIONS["notification"],
            "channel": _text(delivery.get("channel"), "outbox"),
            "delivered": False,
            "outbox_count": int(delivery.get("count") or 0),
            "note": "nothing left the process: the delivery outbox is the record",
        },
    }
    return {"ok": True, "record": record, "result": {"calendar_plan": calendar_plan, "drive_plan": drive_plan}}
