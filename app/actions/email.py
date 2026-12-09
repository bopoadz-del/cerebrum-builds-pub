"""Email: delivery through the configured mail path, refusing loudly when
the operator has not configured one.

SCOPE
  READS  the request payload, SMTP_* deploy settings
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a baked credential, a silent "sent" when no transport is configured
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "email"
ENTITY = "email"
BLOCK_IDS = ["email"]


def _smtp_settings() -> Dict[str, Any]:
    return {
        "host": os.getenv("SMTP_HOST") or "",
        "port": int(os.getenv("SMTP_PORT") or 587),
        "user": os.getenv("SMTP_USER") or "",
        "password": os.getenv("SMTP_PASSWORD") or "",
        "sender": os.getenv("SMTP_FROM") or "",
    }


def _send_smtp(settings: Dict[str, Any], to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings["sender"] or settings["user"]
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings["host"], settings["port"], timeout=10) as client:
        client.ehlo()
        if settings["port"] != 465:
            client.starttls()
            client.ehlo()
        if settings["user"]:
            client.login(settings["user"], settings["password"])
        client.send_message(message)


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    to = str(data.get("to_address") or "").strip()
    subject = str(data.get("subject") or "").strip()
    body = str(data.get("body") or "")
    if not to or not subject:
        return {"ok": True, "record": dict(data), "awaiting_input": True,
                "delivered": False, "blocks_unavailable": ["email: no recipient or subject supplied"]}
    checked = execute("email", {"to": to, "subject": subject, "body": body}, action="send")
    if not ok(checked):
        return {"ok": False, "error": refusal(checked), "block": "email"}
    record = {"to_address": to, "subject": subject, "body": body, "template": data.get("template")}
    message_ref = reference(to, subject, body, prefix="mail")
    settings = _smtp_settings()
    if settings["host"]:
        try:
            _send_smtp(settings, to, subject, body)
        except Exception as exc:
            return {"ok": False, "error": "smtp delivery failed: %s" % exc, "block": "email"}
        return {"ok": True, "record": record, "delivered": True,
                "message_ref": message_ref, "transport": "smtp",
                "block_check": checked}
    return {"ok": True, "record": record, "delivered": False,
            "message_ref": message_ref,
            "blocks_unavailable": ["email: SMTP_HOST is not configured"],
            "block_check": checked}
