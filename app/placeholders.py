"""Declared placeholder connectors.

A capability bound to a provider whose account the customer has not supplied
answers a typed refusal before its handler runs: nothing is stored and the
operator is told exactly which setting is missing.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

PLACEHOLDERS: Dict[str, List[str]] = {
    "escrow_payments_and_commission_split": [
        "CARD_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_E_G_STRIPE_PLACEHOLDER_UNTIL_A_MERCHANT_ACCOUNT_IS_SUPPLIED_CREDENTIALS"
    ],
    "notifications_and_integrations": [
        "GOOGLE_CALENDAR_SYNC_PLACEHOLDER_NOT_LIVE_CREDENTIALS",
        "GOOGLE_DRIVE_DOCUMENT_STORAGE_PLACEHOLDER_NOT_LIVE_CREDENTIALS",
        "SMS_GATEWAY_E_G_TWILIO_PLACEHOLDER_NOT_LIVE_CREDENTIALS",
    ],
}


def settings_for(capability_id: str) -> List[str]:
    return list(PLACEHOLDERS.get(str(capability_id)) or [])


def is_placeholder(capability_id: str) -> bool:
    return bool(settings_for(capability_id))


def refusal(capability_id: str) -> Dict[str, Any]:
    return {
        "ok": False,
        "error": "declared placeholder connector(s) need operator credentials",
        "error_kind": "unavailable",
        "settings": settings_for(capability_id),
    }


def is_declared_refusal(
    capability_id: str, status_code: int, body: Optional[Dict[str, Any]]
) -> bool:
    if not is_placeholder(capability_id):
        return False
    if int(status_code) != 503 or not isinstance(body, dict):
        return False
    return (
        body.get("ok") is False
        and body.get("error_kind") == "unavailable"
        and list(body.get("settings") or []) == settings_for(capability_id)
    )
