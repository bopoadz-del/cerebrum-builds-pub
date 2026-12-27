"""Deploy settings, read lazily on every call and never frozen at import."""

from __future__ import annotations

import math
import os
from pathlib import Path
from urllib.parse import quote

from app.config import policy


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def data_dir() -> str:
    return _raw("DATA_DIR")


def database_url() -> str:
    """The current database address: DATABASE_URL when set, else a SQLite file under DATA_DIR."""
    given = _raw("DATABASE_URL")
    if given:
        return given
    folder = data_dir()
    if not folder:
        return ""
    path = (Path(folder).expanduser().resolve() / "app.db").as_posix()
    return f"sqlite:///{path}"


def auth_secret() -> str:
    """The signing secret, from the environment only. There is no default."""
    return _raw("AUTH_SECRET")


def time_zone() -> str:
    return _raw("TIME_ZONE") or policy.DEFAULT_TIME_ZONE


def public_base_url() -> str:
    return _raw("PUBLIC_BASE_URL")


def platform_admin_email() -> str:
    return _raw("PLATFORM_ADMIN_EMAIL").lower()


def notify_channel() -> str:
    value = _raw("NOTIFY_CHANNEL").lower() or "smtp"
    if value not in policy.NOTIFICATION_CHANNELS:
        raise ValueError(
            f"NOTIFY_CHANNEL must be one of {', '.join(policy.NOTIFICATION_CHANNELS)}, not {value!r}"
        )
    return value


def smtp_host() -> str:
    return _raw("SMTP_HOST")


def smtp_port() -> int:
    value = _raw("SMTP_PORT")
    if not value:
        return 587
    try:
        port = int(value)
    except ValueError as exc:
        raise ValueError("SMTP_PORT must be a whole number from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise ValueError("SMTP_PORT must be a whole number from 1 to 65535")
    return port


def smtp_user() -> str:
    return _raw("SMTP_USER")


def smtp_pass() -> str:
    return _raw("SMTP_PASS")


def default_from_email() -> str:
    return _raw("DEFAULT_FROM_EMAIL") or "con101@localhost"


def smtp_url() -> str:
    given = _raw("SMTP_URL")
    if given:
        return given
    host = smtp_host()
    if not host:
        return ""
    port = smtp_port()
    scheme = "smtps" if port == 465 else "smtp"
    user = smtp_user()
    password = smtp_pass()
    userinfo = ""
    if user:
        userinfo = quote(user, safe="")
        if password:
            userinfo += ":" + quote(password, safe="")
        userinfo += "@"
    sender = default_from_email()
    query = f"?from={quote(sender, safe='')}" if sender else ""
    return f"{scheme}://{userinfo}{host}:{port}{query}"


def email_provider() -> str:
    return _raw("EMAIL_PROVIDER").lower()


def sendgrid_api_key() -> str:
    return _raw("SENDGRID_API_KEY")


def aws_region() -> str:
    return _raw("AWS_REGION")


def chat_timeout_seconds() -> float:
    value = _raw("CHAT_TIMEOUT_SECONDS")
    if not value:
        return 5.0
    try:
        number = float(value)
    except ValueError as exc:
        raise ValueError(f"CHAT_TIMEOUT_SECONDS must be a positive number, not {value!r}") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"CHAT_TIMEOUT_SECONDS must be a positive number, not {value!r}")
    return number
