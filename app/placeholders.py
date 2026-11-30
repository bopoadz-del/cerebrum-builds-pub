"""Declared placeholder connectors.

Two capabilities call an external service that was never confirmed for
this build. They ship as clearly marked placeholders: the POST route
answers HTTP 503 with error_kind "unavailable" naming the setting the
connector needs, before the handler runs, and stores nothing. Nothing
here pretends the integration is live.
"""

from __future__ import annotations

from typing import Any, Dict, List

PLACEHOLDER_CONNECTORS: Dict[str, List[Dict[str, str]]] = {
    "aud_escrow_and_payout_split": [
        {
            "connector": "stripe_card_payments_escrow_acquiring_and_contractor_payouts",
            "setting": "STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS",
        }
    ],
    "calendar_sync_and_sms_notifications": [
        {
            "connector": "google_calendar_sync",
            "setting": "GOOGLE_CALENDAR_SYNC_CREDENTIALS",
        },
        {
            "connector": "sms_gateway_twilio",
            "setting": "SMS_GATEWAY_TWILIO_CREDENTIALS",
        },
    ],
}


def settings_for(capability_id: str) -> List[str]:
    return [item["setting"] for item in PLACEHOLDER_CONNECTORS.get(capability_id, [])]


def connectors_for(capability_id: str) -> List[str]:
    return [item["connector"] for item in PLACEHOLDER_CONNECTORS.get(capability_id, [])]


def refusal_body(capability_id: str) -> Dict[str, Any]:
    settings = settings_for(capability_id)
    return {
        "ok": False,
        "error": (
            "declared placeholder connector(s) are not configured: "
            + ", ".join(connectors_for(capability_id))
        ),
        "error_kind": "unavailable",
        "capability_id": capability_id,
        "connectors": connectors_for(capability_id),
        "settings": settings,
    }


def is_declared_refusal(capability_id: str, status_code: int, body: Any) -> bool:
    if status_code != 503 or not isinstance(body, dict):
        return False
    if body.get("error_kind") != "unavailable" or body.get("ok") is not False:
        return False
    return list(body.get("settings") or []) == settings_for(capability_id)
