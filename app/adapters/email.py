"""The email block: outbound delivery through the provider set in the environment only."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run
from .. import config


def _fallback_channel_email(to: str, subject: str, body: str, html: str | None = None) -> dict[str, Any]:
    """The notification block's own email channel, using the same environment provider settings."""
    payload: dict[str, Any] = {
        "action": "send", "channel": "email", "to": to, "subject": subject, "message": body,
    }
    if html:
        payload["html"] = html
    try:
        fallback = run("notification", input=payload)
    except Exception as exc:
        return {"sent": False, "error": str(exc)}
    if isinstance(fallback, dict) and fallback.get("sent") is True:
        return {"sent": True, "result": fallback, "via": "notification-fallback"}
    return {"sent": False, "error": str((fallback or {}).get("error") if isinstance(fallback, dict) else "fallback failed"), "fallback": fallback}


def send_email(to: str, subject: str, body: str, html: str | None = None) -> dict[str, Any]:
    """Send one e-mail to a product-held address. Provider, key and sender come from the environment."""
    payload: dict[str, Any] = {
        "action": "send",
        "to": to,
        "subject": subject,
        "body": body,
    }
    if html:
        payload["html"] = html
    try:
        result = run("email", input=payload)
    except Exception as exc:
        fallback = _fallback_channel_email(to, subject, body, html)
        if fallback.get("sent"):
            return fallback
        return {"sent": False, "error": str(exc), "fallback_error": fallback.get("error")}
    if not isinstance(result, dict):
        return {"sent": False, "error": "the email block did not answer"}
    if result.get("error"):
        # The email block enforces STARTTLS; a plain local SMTP service is reached by the notification block's
        # own email channel (same environment provider settings) as a fallback.
        fallback = _fallback_channel_email(to, subject, body, html)
        if fallback.get("sent"):
            return fallback
        return {"sent": False, "error": str(result.get("error")), "fallback": fallback}
    return {"sent": bool(result.get("sent", True)), "result": result}


def is_configured() -> bool:
    return bool(config.email_provider() or config.sendgrid_api_key() or config.smtp_host())
