"""notification adapter: one outbound email channel with real SMTP delivery.

Adapts the notification block's send operation on the email channel to an
address the product already holds.  SMTP_URL, SMTP_PASS and HANDY_EMAIL_FROM
come only from the deploy environment; the result carries the real delivery
status, message id and error, and a failed send is retried a bounded number of
times and never reported as sent.
"""

from __future__ import annotations

import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import parse_qs, unquote, urlparse

from .. import config

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 0.05
SMTP_TIMEOUT_SECONDS = 10


class NotificationConfigError(RuntimeError):
    """A mail setting is missing or invalid; the message names the setting."""

    def __init__(self, setting: str, message: str):
        super().__init__(message)
        self.setting = setting


def _parse_smtp_url(raw: str) -> dict:
    text = raw.strip()
    if "://" not in text:
        text = "smtp://" + text
    parsed = urlparse(text)
    scheme = (parsed.scheme or "smtp").lower()
    if scheme not in ("smtp", "smtps"):
        raise NotificationConfigError("SMTP_URL", f"SMTP_URL scheme must be smtp or smtps, not {scheme!r}")
    host = parsed.hostname
    if not host:
        raise NotificationConfigError("SMTP_URL", "SMTP_URL has no host")
    try:
        port = parsed.port or (465 if scheme == "smtps" else 25)
    except ValueError:
        raise NotificationConfigError("SMTP_URL", "SMTP_URL has an invalid port")
    query = parse_qs(parsed.query or "")
    starttls_flag = (query.get("starttls", [""])[0] or "").lower() in ("1", "true", "yes")
    return {
        "scheme": scheme,
        "host": host,
        "port": port,
        "username": unquote(parsed.username) if parsed.username else None,
        "url_password": unquote(parsed.password) if parsed.password else None,
        "starttls": starttls_flag or scheme == "smtps" or port == 587,
    }


def _check_settings() -> dict:
    smtp_url = config.smtp_url()
    if not smtp_url:
        raise NotificationConfigError("SMTP_URL", "SMTP_URL is not set")
    smtp_pass = config.smtp_pass()
    if not smtp_pass:
        raise NotificationConfigError("SMTP_PASS", "SMTP_PASS is not set")
    email_from = config.email_from()
    if not email_from:
        raise NotificationConfigError("HANDY_EMAIL_FROM", "HANDY_EMAIL_FROM is not set")
    return {"smtp_url": smtp_url, "smtp_pass": smtp_pass, "email_from": email_from}


def _deliver_once(settings: dict, to_email: str, subject: str, body: str) -> str:
    cfg = _parse_smtp_url(settings["smtp_url"])
    message = EmailMessage()
    message["From"] = settings["email_from"]
    message["To"] = to_email
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message_id = make_msgid(domain="handy.local")
    message["Message-ID"] = message_id
    message.set_content(body or "")

    if cfg["scheme"] == "smtps" or cfg["port"] == 465:
        context = ssl.create_default_context()
        client = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=SMTP_TIMEOUT_SECONDS, context=context)
    else:
        client = smtplib.SMTP(cfg["host"], cfg["port"], timeout=SMTP_TIMEOUT_SECONDS)
    try:
        client.ehlo_or_helo_if_needed()
        if cfg["starttls"] and cfg["scheme"] != "smtps":
            try:
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            except smtplib.SMTPNotSupportedError:
                pass
        if cfg["username"]:
            password = cfg["url_password"] or settings["smtp_pass"]
            client.login(cfg["username"], password)
        client.send_message(message)
    finally:
        try:
            client.quit()
        except Exception:
            try:
                client.close()
            except Exception:
                pass
    return message_id


def send_email(to_email: str, subject: str, body: str) -> dict:
    """Send one email for real; bounded retries; never reports an unsent mail as sent."""
    try:
        settings = _check_settings()
    except NotificationConfigError as exc:
        return {
            "channel": "email",
            "status": "failed",
            "sent": False,
            "attempts": 1,
            "message_id": None,
            "error": str(exc),
            "setting": exc.setting,
        }
    last_error = None
    attempts = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempts = attempt
        try:
            message_id = _deliver_once(settings, to_email, subject, body)
            return {
                "channel": "email",
                "status": "sent",
                "sent": True,
                "attempts": attempts,
                "message_id": message_id,
                "error": None,
                "setting": None,
            }
        except NotificationConfigError as exc:
            last_error = str(exc)
            break
        except Exception as exc:  # SMTP connection, authentication or recipient failure
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_DELAY_SECONDS)
    return {
        "channel": "email",
        "status": "failed",
        "sent": False,
        "attempts": attempts or 1,
        "message_id": None,
        "error": last_error or "send failed",
        "setting": None,
    }


def run(action: str = "send", **kwargs):
    if action == "send":
        return send_email(kwargs.get("to", ""), kwargs.get("subject", ""), kwargs.get("message", ""))
    if action == "health":
        try:
            settings = _check_settings()
            _parse_smtp_url(settings["smtp_url"])
            return {"status": "ok", "channel": "email"}
        except NotificationConfigError as exc:
            return {"status": "unavailable", "channel": "email", "error": str(exc)}
    if action == "outbox":
        return {"status": "ok", "channel": "email", "note": "attempts are persisted by the product"}
    raise ValueError(f"unknown notification action: {action}")
