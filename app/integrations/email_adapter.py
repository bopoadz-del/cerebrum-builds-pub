"""Adapter over the pulled email block, used only when EMAIL_PROVIDER selects its own sender."""

from __future__ import annotations

import os
from typing import Any

from factory_stamped.store_blocks import run

from app.config import settings
from app.core.errors import unavailable

SUPPORTED_PROVIDERS = ("sendgrid", "ses", "smtp")


def provider_selected() -> str | None:
    provider = settings.email_provider()
    if not provider:
        return None
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(
            f"EMAIL_PROVIDER must be one of {', '.join(SUPPORTED_PROVIDERS)} when set, not {provider!r}"
        )
    return provider


def _sync_environment() -> None:
    mapping = {
        "EMAIL_PROVIDER": settings.email_provider(),
        "SENDGRID_API_KEY": settings.sendgrid_api_key(),
        "AWS_REGION": settings.aws_region(),
        "SMTP_HOST": settings.smtp_host(),
        "SMTP_PORT": str(settings.smtp_port()),
        "SMTP_USER": settings.smtp_user(),
        "SMTP_PASS": settings.smtp_pass(),
        "DEFAULT_FROM_EMAIL": settings.default_from_email(),
    }
    for name, value in mapping.items():
        if value:
            os.environ[name] = value


def send_email(to: str, subject: str, body: str) -> dict[str, Any]:
    provider = provider_selected()
    if provider is None:
        raise ValueError(
            "EMAIL_PROVIDER is not set to SendGrid, SES or SMTP; the notification block's own SMTP path is used"
        )
    _sync_environment()
    try:
        result = run(
            "email",
            action="send",
            input={"to": to, "subject": subject, "body": body},
        )
    except RuntimeError as exc:
        raise unavailable(f"The email block refused the message: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise unavailable(f"The email block could not be reached: {exc}") from exc
    if not isinstance(result, dict) or not result.get("sent"):
        raise unavailable("The email block did not accept the message")
    return result
