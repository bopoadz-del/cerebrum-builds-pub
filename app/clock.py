"""One source for today, now and time-zone conversion (TIME_ZONE, default UTC)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import get_settings


def zone(name: Optional[str] = None) -> ZoneInfo:
    wanted = (name or get_settings().time_zone or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(wanted)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now(tz: Optional[str] = None) -> datetime:
    return now_utc().astimezone(zone(tz))


def today(tz: Optional[str] = None) -> date:
    return now(tz).date()


def today_iso(tz: Optional[str] = None) -> str:
    return today(tz).isoformat()


def now_iso(tz: Optional[str] = None) -> str:
    return now(tz).isoformat()


def parse_iso(value: Any, field: str = "datetime", *, default_tz: Optional[str] = None) -> datetime:
    """Parse an ISO date or datetime. Naive datetimes take the given zone (or deploy TIME_ZONE)."""
    from .errors import unprocessable
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            # date only is accepted for datetime fields as midnight
            try:
                d = date.fromisoformat(text[:10])
                parsed = datetime.combine(d, time.min)
            except ValueError:
                raise unprocessable(f"{field} must be an ISO date or datetime", field)
    else:
        raise unprocessable(f"{field} must be an ISO date or datetime", field)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone(default_tz))
    return parsed


def to_local(value: Any, tz: Optional[str] = None, field: str = "datetime") -> str:
    dt = parse_iso(value, field, default_tz=tz)
    return dt.astimezone(zone(tz)).isoformat()


def format_local(value: Any, tz: Optional[str] = None, fmt: str = "%Y-%m-%d %H:%M %Z") -> str:
    if value in (None, ""):
        return ""
    try:
        dt = parse_iso(value, "datetime", default_tz=tz)
    except Exception:
        return str(value)
    return dt.astimezone(zone(tz)).strftime(fmt)


def hours_between(earlier: datetime, later: datetime) -> float:
    return (later - earlier).total_seconds() / 3600.0


def add_hours(dt: datetime, hours: float) -> datetime:
    return dt + timedelta(hours=hours)
