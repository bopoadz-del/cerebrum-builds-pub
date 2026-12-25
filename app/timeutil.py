"""One place for the user's day and time: FLEET101_TIMEZONE (default Australia/Sydney).

Every rule that depends on today or on the hour of day reads the clock from here, never
the server's own time zone. Datetimes sent by callers carry an offset and are kept as such.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from . import config
from .errors import field_error


def tz() -> ZoneInfo:
    name = config.timezone_name()
    try:
        return ZoneInfo(name)
    except Exception as exc:  # bad tz name
        raise field_error("FLEET101_TIMEZONE", f"FLEET101_TIMEZONE is not a known time zone: {name!r}") from exc


def now() -> datetime:
    return datetime.now(tz())


def today() -> date:
    return now().date()


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def parse_date(value, field: str = "date") -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        raise field_error(field, "a date like 2024-03-01 is required")
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError:
        raise field_error(field, "must be a date like 2024-03-01")
    return parsed


def date_str(value) -> str:
    return parse_date(value).isoformat()


def parse_datetime(value, field: str = "datetime") -> datetime:
    """An ISO datetime with an explicit offset, e.g. 2024-01-25T07:30:00+11:00."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise field_error(field, "must carry a time zone offset, such as +11:00")
        return value
    if not isinstance(value, str) or not value.strip():
        raise field_error(field, "an ISO datetime with a time zone offset is required")
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise field_error(field, "must be an ISO datetime such as 2024-01-25T07:30:00+11:00")
    if parsed.tzinfo is None:
        raise field_error(field, "must carry a time zone offset, such as +11:00")
    return parsed


def to_user_datetime(value: str | datetime) -> datetime:
    dt = parse_datetime(value)
    return dt.astimezone(tz())


def dt_str(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def normalize_datetime(value, field: str = "datetime") -> str:
    return dt_str(parse_datetime(value, field))


def day_of(value: str | datetime) -> date:
    """The user's calendar day of an instant."""
    return to_user_datetime(value).date()


def hours_between(start: str | datetime, end: str | datetime) -> Decimal:
    """end minus start in hours, rounded half-up to two decimal places."""
    a = parse_datetime(start)
    b = parse_datetime(end)
    seconds = Decimal(str((b - a).total_seconds()))
    hours = seconds / Decimal(3600)
    return hours.quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")


def add_days(value: date, days: int) -> date:
    return value + timedelta(days=days)


def combine_end_of_day(value: date) -> datetime:
    return datetime.combine(value, time(0, 0), tzinfo=tz())


def grace_hours() -> Decimal:
    return config.overdue_grace_hours()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
