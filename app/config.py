"""Deploy settings read from the environment on every load."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

DEFAULT_TIMEZONE = "UTC"


class ConfigError(RuntimeError):
    pass


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return default if value is None else value.strip()


def data_dir() -> str:
    return _env("DATA_DIR", "./data") or "./data"


def database_url() -> str:
    given = _env("DATABASE_URL")
    if given:
        return given
    folder = Path(data_dir()).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(folder / 'app.db').as_posix()}"


def site_timezone() -> str:
    return _env("SITE_TIMEZONE", DEFAULT_TIMEZONE) or DEFAULT_TIMEZONE


def public_base_url() -> str:
    return (_env("PUBLIC_BASE_URL", "http://localhost:8000") or "http://localhost:8000").rstrip("/")


def auth_secret() -> str:
    secret = _env("AUTH_SECRET")
    if not secret:
        raise ConfigError("AUTH_SECRET is required and has no default: set it in the deploy environment")
    if len(secret) < 32:
        raise ConfigError("AUTH_SECRET must be at least 32 characters long")
    return secret


def first_admin_email() -> str:
    return _env("FIRST_ADMIN_EMAIL").lower()


def first_admin_setup_code() -> str:
    return _env("FIRST_ADMIN_SETUP_CODE")


#: Values that never count as proof for the first administrator.
_DEFAULT_CODES = {
    "", "changeme", "change-me", "change_me", "default", "setup", "setup-code", "set-up-code",
    "password", "secret", "admin", "test", "testing", "example", "sample", "1234567890",
    "choose-a-long-random-setup-code", "replace-with-a-long-random-setup-code",
}


def setup_code_is_valid(code: str) -> bool:
    """A long random one-time code: never empty, short or a known default."""
    if not isinstance(code, str):
        return False
    text = code.strip()
    if len(text) < 16 or text.lower() in _DEFAULT_CODES:
        return False
    low = text.lower()
    for bad in ("changeme", "change-me", "placeholder", "example", "your-", "replace-with", "choose-a"):
        if bad in low:
            return False
    return True


def audit_secret() -> Optional[str]:
    value = _env("AUDIT_SECRET")
    return value or None


def local_drive_root() -> str:
    return _env("LOCAL_DRIVE_ROOT") or data_dir()


def email_provider() -> str:
    return _env("EMAIL_PROVIDER")


def sendgrid_api_key() -> str:
    return _env("SENDGRID_API_KEY")


def smtp_host() -> str:
    return _env("SMTP_HOST")


def smtp_port() -> str:
    return _env("SMTP_PORT", "587") or "587"


def smtp_user() -> str:
    return _env("SMTP_USER")


def smtp_pass() -> str:
    return _env("SMTP_PASS")


def aws_region() -> str:
    return _env("AWS_REGION")


def default_from_email() -> str:
    return _env("DEFAULT_FROM_EMAIL")


def kimi_api_key() -> str:
    return _env("KIMI_API_KEY") or _env("MOONSHOT_API_KEY")


def validate_startup() -> None:
    """Refuses to start without the signing secret the auth block requires."""
    auth_secret()
