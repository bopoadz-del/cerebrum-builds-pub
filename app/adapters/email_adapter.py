"""Real outbound e-mail through SMTP, SendGrid or Amazon SES.

Recipients are always resolved by the product from held records before this
adapter is called.  Nothing here invents an address or pretends a message was
delivered when the provider refused it.
"""
from __future__ import annotations

import base64
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any
from urllib.parse import unquote, urlparse

from app import config
from app.errors import ApiError

try:
    import requests  # type: ignore
except Exception:  # noqa: BLE001
    requests = None


def provider_name() -> str:
    settings = config.email_settings()
    explicit = (settings.get("provider") or "").strip().lower()
    if explicit:
        return explicit
    if settings.get("smtp_url") or settings.get("smtp_host"):
        return "smtp"
    if settings.get("sendgrid_api_key"):
        return "sendgrid"
    if settings.get("aws_region"):
        return "ses"
    return "unconfigured"


def _from_address(settings: dict[str, Any]) -> str:
    return (
        settings.get("default_from_email")
        or settings.get("smtp_user")
        or "no-reply@maintenance.local"
    )


def _send_smtp(to_email: str, subject: str, body: str, settings: dict[str, Any], attachments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    host = settings.get("smtp_host")
    port_raw = settings.get("smtp_port")
    user = settings.get("smtp_user")
    password = settings.get("smtp_pass")
    smtp_url = settings.get("smtp_url")
    use_ssl = False
    starttls = False
    if smtp_url:
        # SMTP_URL is the single source of truth for the SMTP endpoint when it is set.
        parsed = urlparse(smtp_url if "://" in smtp_url else "smtp://" + smtp_url)
        scheme = (parsed.scheme or "").lower()
        host = parsed.hostname or host
        if parsed.port:
            port = parsed.port
        else:
            port = 465 if scheme in ("smtps", "smtp+ssl") else 587
        user = unquote(parsed.username) if parsed.username else None
        password = unquote(parsed.password) if parsed.password else None
        use_ssl = scheme in ("smtps", "smtp+ssl") or port == 465
        starttls = scheme in ("smtp", "smtp+starttls") and not use_ssl
    else:
        if not host:
            raise RuntimeError("SMTP_HOST is not set")
        if port_raw:
            try:
                port = int(port_raw)
            except ValueError as exc:
                raise RuntimeError("SMTP_PORT must be a whole number") from exc
        else:
            port = 587 if user else 25
        use_ssl = port == 465
        starttls = (port == 587 and bool(user))
    timeout = 6
    message = EmailMessage()
    message["From"] = _from_address(settings)
    message["To"] = to_email
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain="maintenance.local")
    message.set_content(body)
    for attachment in attachments or []:
        try:
            raw = base64.b64decode(attachment.get("content_base64") or "")
        except Exception:  # noqa: BLE001
            raw = b""
        if not raw:
            continue
        ctype = str(attachment.get("content_type") or "application/octet-stream")
        maintype, _, subtype = ctype.partition("/")
        message.add_attachment(raw, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=str(attachment.get("filename") or "attachment.bin"))
    message_id = message["Message-ID"]
    if use_ssl:
        server = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
    try:
        server.ehlo()
        if starttls:
            try:
                if server.has_extn("starttls"):
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
            except smtplib.SMTPException:
                pass
        if user:
            server.login(user, password or "")
        refused = server.send_message(message)
        if refused:
            raise RuntimeError(f"recipient refused: {', '.join(refused.keys())}")
    finally:
        try:
            server.quit()
        except Exception:  # noqa: BLE001
            try:
                server.close()
            except Exception:  # noqa: BLE001
                pass
    return {"sent": True, "channel": "smtp", "message_id": message_id, "error": ""}


def _send_sendgrid(to_email: str, subject: str, body: str, settings: dict[str, Any], attachments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    key = settings.get("sendgrid_api_key")
    if not key:
        raise RuntimeError("SENDGRID_API_KEY is not set")
    if requests is None:
        raise RuntimeError("the requests package is not installed")
    payload = {
        "personalizations": [{"to": [{"email": to_email}]}],
        "from": {"email": _from_address(settings)},
        "subject": subject,
        "content": [{"type": "text/plain", "value": body}],
    }
    if attachments:
        payload["attachments"] = [
            {
                "content": attachment.get("content_base64") or "",
                "filename": attachment.get("filename") or "attachment.bin",
                "type": attachment.get("content_type") or "application/octet-stream",
                "disposition": "attachment",
            }
            for attachment in attachments
        ]
    response = requests.post(
        "https://api.sendgrid.com/v3/mail/send",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=payload,
        timeout=8,
    )
    if response.status_code not in (200, 201, 202):
        raise RuntimeError(f"SendGrid refused the message: HTTP {response.status_code} {response.text[:160]}")
    message_id = response.headers.get("X-Message-Id") or f"sendgrid-{response.status_code}"
    return {"sent": True, "channel": "sendgrid", "message_id": message_id, "error": ""}


def _send_ses(to_email: str, subject: str, body: str, settings: dict[str, Any], attachments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    region = settings.get("aws_region")
    if not region:
        raise RuntimeError("AWS_REGION is not set")
    ses_settings = dict(settings)
    ses_settings["smtp_host"] = settings.get("smtp_host") or f"email-smtp.{region}.amazonaws.com"
    if not ses_settings.get("smtp_port"):
        ses_settings["smtp_port"] = "465" if settings.get("smtp_user") else "587"
    result = _send_smtp(to_email, subject, body, ses_settings, attachments=attachments)
    result["channel"] = "ses"
    return result


def send_email(to_email: str, subject: str, body: str, attachments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Deliver one message and return the provider's real state.

    A provider error is returned as sent=False with the reason; callers record it
    and retry later without ever marking the message sent.
    """
    settings = config.email_settings()
    provider = provider_name()
    if not to_email or "@" not in to_email:
        return {"sent": False, "channel": provider, "message_id": "", "error": "the held recipient has no usable e-mail address"}
    try:
        if provider == "smtp":
            return _send_smtp(to_email, subject, body, settings, attachments=attachments)
        if provider == "sendgrid":
            return _send_sendgrid(to_email, subject, body, settings, attachments=attachments)
        if provider in ("ses", "aws", "aws_ses"):
            return _send_ses(to_email, subject, body, settings, attachments=attachments)
        return {
            "sent": False,
            "channel": provider,
            "message_id": "",
            "error": "EMAIL_PROVIDER is not configured (set EMAIL_PROVIDER=smtp/sendgrid/ses and the provider settings)",
        }
    except Exception as exc:  # noqa: BLE001
        return {"sent": False, "channel": provider, "message_id": "", "error": f"{type(exc).__name__}: {str(exc)[:240]}"}
