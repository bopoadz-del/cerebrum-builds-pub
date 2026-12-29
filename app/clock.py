"""One place for today, now and parsing/formatting times in the site team's own time zone."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from . import config


def site_zone() -> ZoneInfo:
    name = config.site_timezone()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=f"SITE_TIMEZONE is not a known time zone: {name}") from exc


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_site() -> datetime:
    return now_utc().astimezone(site_zone())


def today_site() -> date:
    return now_site().date()


def to_site(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime.combine(value, time.min)
    if value.tzinfo is None:
        value = value.replace(tzinfo=site_zone())
    return value.astimezone(site_zone())


def iso_site(value: Any) -> Optional[str]:
    dt = to_site(value)
    return None if dt is None else dt.isoformat()


def parse_datetime(value: Any, field: str) -> datetime:
    """Parse a date-time the way people write it (ISO with or without offset); naive uses site time."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=422, detail=f"{field}: not a valid date and time")
    else:
        raise HTTPException(status_code=422, detail=f"{field}: a date and time is required")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=site_zone())
    return parsed.astimezone(timezone.utc)


def parse_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            try:
                return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            except ValueError:
                pass
    raise HTTPException(status_code=422, detail=f"{field}: not a valid date (use YYYY-MM-DD)")


def refuse_future_datetime(value: datetime, field: str) -> None:
    if value > now_utc():
        raise HTTPException(status_code=422, detail=f"{field}: a time in the future is not allowed")


def refuse_future_date(value: date, field: str) -> None:
    if value > today_site():
        raise HTTPException(status_code=422, detail=f"{field}: a day in the future is not allowed")


def day_end_site(day: date) -> datetime:
    return datetime.combine(day, time(23, 59, 59), tzinfo=site_zone())


def date_site(value: Any) -> Optional[date]:
    dt = to_site(value)
    return None if dt is None else dt.date()


def days_between(start: date, end: date) -> int:
    return (end - start).days


def add_days(day: date, days: int) -> date:
    return day + timedelta(days=days)
