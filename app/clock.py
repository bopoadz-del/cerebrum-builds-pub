"""The product's single source of shop-local today and now.

Every time rule in HireDesk obtains its day here, reading SHOP_TIMEZONE
(default Asia/Dubai). Never the server clock, never the database clock.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app import config


def tzinfo():
    name = config.timezone_name()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        if name in ("Asia/Dubai", "UTC+4", "GST"):
            return timezone(timedelta(hours=4), name="Asia/Dubai")
        if name.upper() in ("UTC", "ETC/UTC"):
            return timezone.utc
        return timezone.utc


def now() -> datetime:
    """Now in the shop's own timezone, aware."""
    fixed = (os.environ.get("HIREDESK_NOW") or "").strip()
    if fixed:
        try:
            parsed = datetime.fromisoformat(fixed)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=tzinfo())
            return parsed.astimezone(tzinfo())
        except ValueError:
            pass
    return datetime.now(tzinfo())


def today() -> date:
    """The shop-local day, from one place."""
    return now().date()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def at_noon_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def parse_date(value, field: str = "date") -> date:
    """A date as people write it, or the test harness's {"day": n}."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, dict) and "day" in value:
        try:
            n = int(value["day"])
        except (TypeError, ValueError):
            raise ValueError(f"{field} must be a date")
        return today() + timedelta(days=n)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{field} is required")
        if text.lower() == "today":
            return today()
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            raise ValueError(f"{field} must be a date such as 2026-01-31")
    raise ValueError(f"{field} is required")
