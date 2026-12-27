"""One place for today, now, due-day counting and future-date checks in the users' zone."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import settings
from app.core.errors import unprocessable

_UTC = UTC


def user_zone() -> ZoneInfo:
    name = settings.time_zone()
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"TIME_ZONE is not a valid time zone: {name!r}") from exc


def now_utc() -> datetime:
    return datetime.now(_UTC)


def now_local() -> datetime:
    return now_utc().astimezone(user_zone())


def today() -> date:
    """The day where the users are, never the server's own."""
    return now_local().date()


def ensure_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        value = value.replace(tzinfo=user_zone())
    return value.astimezone(_UTC)


def parse_datetime(value: str | datetime | None, *, field: str = "datetime") -> datetime:
    if isinstance(value, datetime):
        return ensure_aware_utc(value)
    if not isinstance(value, str) or not value.strip():
        raise unprocessable(f"{field} is required", field=field)
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise unprocessable(f"{field} must be a date and time people can read, like 2024-01-02T08:00:00", field=field) from exc
    return ensure_aware_utc(parsed)


def parse_date(value: str | date | None, *, field: str = "date") -> date:
    if isinstance(value, datetime):
        return ensure_aware_utc(value).astimezone(user_zone()).date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise unprocessable(f"{field} is required", field=field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise unprocessable(f"{field} must be a date like 2024-01-02", field=field) from exc


def day_of(moment: datetime) -> date:
    """The users' calendar day of a moment."""
    return ensure_aware_utc(moment).astimezone(user_zone()).date()


def is_future_datetime(moment: datetime) -> bool:
    return ensure_aware_utc(moment) > now_utc()


def is_future_date(day: date) -> bool:
    return day > today()


def add_days(day: date, amount: int) -> date:
    return day + timedelta(days=int(amount))


def days_between(start: date, end: date) -> int:
    return (end - start).days


def iso_datetime(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return ensure_aware_utc(moment).isoformat()


def iso_date(day: date | None) -> str | None:
    if day is None:
        return None
    if isinstance(day, datetime):
        day = day.date()
    return day.isoformat()
