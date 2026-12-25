"""Adapter over the whole email block.

One stored notice is sent through the provider the environment configures: EMAIL_PROVIDER,
SENDGRID_API_KEY, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, AWS_REGION, DEFAULT_FROM_EMAIL.
The recipient is always an address the product already holds for the account; no request
supplies an address.
"""

from __future__ import annotations

from typing import Any

from . import config
from .block_runner import run_raw


def send_email(to: str, subject: str, body: str, html: str | None = None) -> dict[str, Any]:
    """Send one message through the email block. Returns {sent, error, provider, message_id}."""
    if not to or "@" not in to:
        return {"sent": False, "error": "no held email address"}
    settings = config.email_settings()
    payload: dict[str, Any] = {"to": to.strip(), "subject": subject, "body": body}
    if html:
        payload["html"] = html
    out = run_raw("email", action="send", input=payload)
    if not isinstance(out, dict):
        return {"sent": False, "error": "the email block gave no answer"}
    if out.get("sent") is True or out.get("status") == "success":
        return {"sent": True, "error": None, "provider": out.get("provider") or settings.get("EMAIL_PROVIDER"), "message_id": out.get("message_id")}
    err = out.get("error") or out.get("detail") or "the email provider refused the message"
    return {"sent": False, "error": str(err), "provider": out.get("provider") or settings.get("EMAIL_PROVIDER"), "message_id": None}
