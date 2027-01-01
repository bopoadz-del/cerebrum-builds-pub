"""The single place the product reads the day and the time: the shop's own calendar day (PLATFORM_TIMEZONE)."""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import SettingMissing

DEFAULT_TIMEZONE = "Australia/Sydney"


def timezone_name() -> str:
    raw = os.environ.get("PLATFORM_TIMEZONE")
    if raw is None:
        return DEFAULT_TIMEZONE
    name = raw.strip()
    if not name:
        raise SettingMissing("PLATFORM_TIMEZONE is set but empty")
    return name


def tz() -> ZoneInfo:
    name = timezone_name()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise SettingMissing(f"PLATFORM_TIMEZONE is not a known time zone: {name}") from None


def now() -> datetime:
    return datetime.now(timezone.utc).astimezone(tz())


def today() -> date:
    return now().date()


def stamp() -> str:
    """Now, as the product stores it: an ISO moment with its zone."""
    return now().isoformat()


def parse_day(value: str, field: str = "date") -> date:
    from .errors import Invalid
    if not isinstance(value, str):
        raise Invalid(f"{field} must be a date, as YYYY-MM-DD", field=field)
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise Invalid(f"{field} must be a date, as YYYY-MM-DD", field=field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise Invalid(f"{field} is not a real date: {value!r}", field=field) from None


def day_of(stamp_text: str | None) -> date | None:
    """The shop's calendar day of a stored ISO moment."""
    if not stamp_text:
        return None
    try:
        moment = datetime.fromisoformat(stamp_text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz())
    return moment.astimezone(tz()).date()


def local_iso(value) -> str | None:
    """A stored moment shown as the shop's own time, with its zone."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(tz()).isoformat()
