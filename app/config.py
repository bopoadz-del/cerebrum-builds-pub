"""Deploy settings for Handy, read from the environment at call time.

Nothing secret is hardwired here: every setting is read from the deploy
environment whenever it is used, so a reloaded app or a changed environment
is picked up.  ``local_today`` is the single place every date rule reads
today's day from.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_DATA_DIR = "data"
DEFAULT_TIMEZONE = "Asia/Dubai"


class ConfigError(RuntimeError):
    """A deploy setting is missing or invalid; the message names it."""

    def __init__(self, setting: str, message: str):
        super().__init__(message)
        self.setting = setting


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def data_dir_setting() -> str:
    return _env("HANDY_DATA_DIR") or DEFAULT_DATA_DIR


def data_dir() -> Path:
    return Path(data_dir_setting())


def timezone_name() -> str:
    return _env("HANDY_TIMEZONE") or DEFAULT_TIMEZONE


def local_zone() -> ZoneInfo:
    name = timezone_name()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise ConfigError("HANDY_TIMEZONE", f"HANDY_TIMEZONE is not a valid time zone: {name!r}")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


def now_local() -> datetime:
    return datetime.now(local_zone())


def local_today() -> date:
    """The one place every date rule reads today's day from."""
    return now_local().date()


def local_date_of(timestamp: str) -> date:
    """Local calendar day of a stored UTC ISO timestamp."""
    try:
        parsed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
    except ValueError:
        raise ConfigError("HANDY_TIMEZONE", f"unparseable stored timestamp: {timestamp!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(local_zone()).date()


def secret_key() -> str:
    return _env("HANDY_SECRET_KEY")


def secret_key_or_error() -> str:
    key = secret_key()
    if not key:
        raise ConfigError("HANDY_SECRET_KEY", "HANDY_SECRET_KEY is not set")
    return key


def email_from() -> str:
    return _env("HANDY_EMAIL_FROM")


def smtp_url() -> str:
    return _env("SMTP_URL")


def smtp_pass() -> str:
    return _env("SMTP_PASS")
