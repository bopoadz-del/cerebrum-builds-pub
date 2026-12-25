"""Deploy settings read from the environment each time the product needs them.

Nothing is cached here and no secret or figure is written in code: every value below is an
operator setting. A missing required setting raises ConfigError naming the setting.
"""

from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

from factory_stamped import money_settings


class ConfigError(RuntimeError):
    """A deploy setting is missing or not usable."""

    def __init__(self, setting: str, message: str | None = None) -> None:
        self.setting = setting
        super().__init__(message or f"{setting} is not set")


def _get(name: str, default: str | None = None) -> str:
    value = os.getenv(name)
    if value is None:
        return default or ""
    return value.strip()


def data_dir() -> str:
    value = _get("DATA_DIR")
    if not value:
        raise ConfigError("DATA_DIR")
    Path(value).mkdir(parents=True, exist_ok=True)
    return value


def database_url() -> str:
    """DATABASE_URL when set, else sqlite:///{DATA_DIR}/fleet101.db."""
    url = _get("DATABASE_URL")
    if url:
        return url
    folder = data_dir()
    return f"sqlite:///{Path(folder) / 'fleet101.db'}"


def database_url_or_none() -> str | None:
    try:
        return database_url()
    except ConfigError:
        return None


def auth_secret() -> str:
    secret = _get("AUTH_SECRET")
    if not secret:
        raise ConfigError("AUTH_SECRET")
    if len(secret.encode("utf-8")) < 32 or len(set(secret)) < 8:
        raise ConfigError(
            "AUTH_SECRET",
            "AUTH_SECRET must be at least 32 characters long and random (at least 8 different characters)",
        )
    return secret


def first_admin_email() -> str | None:
    value = _get("FLEET101_FIRST_ADMIN_EMAIL").lower()
    return value or None


def timezone_name() -> str:
    return _get("FLEET101_TIMEZONE") or "Australia/Sydney"


def overdue_grace_hours() -> Decimal:
    raw = _get("FLEET101_OVERDUE_GRACE_HOURS") or "24"
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ConfigError("FLEET101_OVERDUE_GRACE_HOURS", "FLEET101_OVERDUE_GRACE_HOURS must be a number of hours")
    if value < 0:
        raise ConfigError("FLEET101_OVERDUE_GRACE_HOURS", "FLEET101_OVERDUE_GRACE_HOURS must be 0 or more")
    return value


def email_settings() -> dict[str, str]:
    return {
        "EMAIL_PROVIDER": _get("EMAIL_PROVIDER"),
        "SENDGRID_API_KEY": _get("SENDGRID_API_KEY"),
        "SMTP_HOST": _get("SMTP_HOST"),
        "SMTP_PORT": _get("SMTP_PORT") or "587",
        "SMTP_USER": _get("SMTP_USER"),
        "SMTP_PASS": _get("SMTP_PASS"),
        "AWS_REGION": _get("AWS_REGION"),
        "DEFAULT_FROM_EMAIL": _get("DEFAULT_FROM_EMAIL"),
    }


def kimi_api_key() -> str | None:
    return _get("KIMI_API_KEY") or None


def platform_country() -> str:
    return money_settings.country()


def platform_currency() -> str:
    return money_settings.currency()


def platform_tax_rate() -> str:
    return format(Decimal(str(money_settings.tax_rate())), "f")
