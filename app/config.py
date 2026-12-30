"""Deploy settings of HireDesk, read from the environment on every call.

Stated defaults: PLATFORM_COUNTRY=AE, PLATFORM_CURRENCY=AED,
PLATFORM_TAX_RATE=0.05, SHOP_TIMEZONE=Asia/Dubai.
AUTH_SECRET and AUDIT_SECRET are required and have no default.
Setup codes and the platform administrator are optional: an empty, missing
or default value means the corresponding open action is refused, never a
boot failure.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_COUNTRY = "AE"
DEFAULT_CURRENCY = "AED"
DEFAULT_TAX_RATE = "0.05"
DEFAULT_TIMEZONE = "Asia/Dubai"
DEFAULT_PUBLIC_URL = "http://localhost:8000"

#: Values that are a placeholder, never real proof.
_DEFAULT_CODES = frozenset(
    {
        "",
        "changeme",
        "change-me",
        "change_me",
        "default",
        "setup",
        "setup-code",
        "open-code",
        "admin-setup-code",
        "secret",
        "password",
        "test",
        "example",
        "replace-me",
        "your-code-here",
        "todo",
        "admin",
        "123456",
    }
)


class ConfigMissing(RuntimeError):
    """A required deploy setting is not set."""

    def __init__(self, name: str) -> None:
        super().__init__(f"{name} is not set")
        self.name = name


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def data_dir() -> str:
    """The folder DATA_DIR names (created when missing), else ./data."""
    folder = _env("DATA_DIR") or str(Path.cwd() / "data")
    Path(folder).mkdir(parents=True, exist_ok=True)
    return folder


def db_target() -> str:
    """DATABASE_URL when set, else the SQLite file under DATA_DIR."""
    given = _env("DATABASE_URL")
    if given:
        return given
    return str(Path(data_dir()) / "app.db")


def database_url() -> str:
    """A SQLAlchemy URL for the same database db_target names."""
    given = _env("DATABASE_URL")
    if given:
        return given
    return f"sqlite:///{Path(data_dir()) / 'app.db'}"


def auth_secret() -> str:
    value = _env("AUTH_SECRET")
    if not value:
        raise ConfigMissing("AUTH_SECRET")
    return value


def audit_secret() -> str:
    value = _env("AUDIT_SECRET")
    if not value:
        raise ConfigMissing("AUDIT_SECRET")
    return value


def timezone_name() -> str:
    return _env("SHOP_TIMEZONE") or DEFAULT_TIMEZONE


def platform_country() -> str:
    """PLATFORM_COUNTRY as declared, default AE."""
    return _env("PLATFORM_COUNTRY") or DEFAULT_COUNTRY


def platform_currency() -> str:
    """PLATFORM_CURRENCY as declared, default AED."""
    return _env("PLATFORM_CURRENCY") or DEFAULT_CURRENCY


def platform_tax_rate() -> str:
    """PLATFORM_TAX_RATE as declared, default 0.05 (5%)."""
    return _env("PLATFORM_TAX_RATE") or DEFAULT_TAX_RATE


def apply_platform_defaults() -> None:
    """Put the stated defaults in the environment where the operator set nothing.

    money_settings reads PLATFORM_COUNTRY, PLATFORM_CURRENCY and PLATFORM_TAX_RATE
    from the environment and has no default of its own; the stated defaults of
    this product live here and are applied only when a variable is unset or empty.
    """
    for name, reader in (
        ("PLATFORM_COUNTRY", platform_country),
        ("PLATFORM_CURRENCY", platform_currency),
        ("PLATFORM_TAX_RATE", platform_tax_rate),
    ):
        if not _env(name):
            os.environ[name] = reader()


def public_url() -> str:
    return (_env("PLATFORM_PUBLIC_URL") or DEFAULT_PUBLIC_URL).rstrip("/")


def _usable_code(value: str) -> bool:
    if not value or len(value) < 8:
        return False
    lowered = value.lower()
    if lowered in _DEFAULT_CODES:
        return False
    for hint in ("changeme", "change-me", "default", "example", "replace", "setup-code", "open-code", "admin-setup-code"):
        if hint in lowered and len(lowered) < 40:
            # sample codes carry a random suffix (open-code-7f3a...); only placeholders are refused
            if lowered in _DEFAULT_CODES:
                return False
    return True


def shop_open_code() -> str:
    """SHOP_OPEN_SETUP_CODE when it is real proof, else empty."""
    value = _env("SHOP_OPEN_SETUP_CODE")
    return value if _usable_code(value) else ""


def platform_admin_email() -> str:
    return _env("PLATFORM_ADMIN_EMAIL")


def platform_admin_code() -> str:
    value = _env("PLATFORM_ADMIN_SETUP_CODE")
    return value if _usable_code(value) else ""


def mail_provider_settings() -> dict:
    return {
        "EMAIL_PROVIDER": _env("EMAIL_PROVIDER"),
        "SENDGRID_API_KEY": _env("SENDGRID_API_KEY"),
        "SMTP_HOST": _env("SMTP_HOST"),
        "SMTP_PORT": _env("SMTP_PORT"),
        "SMTP_USER": _env("SMTP_USER"),
        "SMTP_PASS": _env("SMTP_PASS"),
        "AWS_REGION": _env("AWS_REGION"),
        "DEFAULT_FROM_EMAIL": _env("DEFAULT_FROM_EMAIL"),
    }
