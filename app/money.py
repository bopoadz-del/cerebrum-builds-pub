"""Money settings and the users' business day, read from one place."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from factory_stamped import money_settings
from app import config
from app.errors import ApiError, as_decimal


def _setting_error(exc: Exception) -> ApiError:
    message = str(exc)
    field = message.split(" ", 1)[0] if message else None
    return ApiError(503, message, field=field)


def require_country() -> str:
    try:
        return money_settings.country()
    except Exception as exc:  # MoneySettingMissing / Invalid
        raise _setting_error(exc) from exc


def require_currency() -> str:
    try:
        return money_settings.currency().upper()
    except Exception as exc:  # MoneySettingMissing / Invalid
        raise _setting_error(exc) from exc


def require_tax_rate() -> Decimal:
    try:
        value = money_settings.tax_rate()
    except Exception as exc:  # MoneySettingMissing / Invalid
        raise _setting_error(exc) from exc
    return Decimal(str(value))


def require_rate(name: str) -> Decimal:
    try:
        return Decimal(str(money_settings.rate(name)))
    except Exception as exc:  # MoneySettingMissing / Invalid / ValueError
        raise _setting_error(exc) from exc


def half_up(value: Decimal, places: int = 2) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def money(value: Decimal) -> Decimal:
    return half_up(value, 2)


def tax_for(subtotal: Decimal) -> Decimal:
    rate = require_tax_rate()
    return half_up(subtotal * rate, 2)


def business_zone() -> ZoneInfo:
    name = config.timezone_name()
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ApiError(503, f"PLATFORM_TIME_ZONE is not a known time zone: {name}", field="PLATFORM_TIME_ZONE") from exc


def business_now() -> datetime:
    return datetime.now(business_zone())


def business_today() -> date:
    return business_now().date()


def business_now_iso() -> str:
    return business_now().isoformat(timespec="seconds")


def business_day_start_iso(day: date | None = None) -> str:
    day = day or business_today()
    return datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=business_zone()).isoformat(timespec="seconds")


def today_str() -> str:
    return business_today().isoformat()


def parse_period(period: str) -> tuple[int, int]:
    raw = str(period or "").strip()
    parts = raw.split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2 or not all(p.isdigit() for p in parts):
        raise ApiError(422, "period must be in YYYY-MM form", field="period")
    year, month = int(parts[0]), int(parts[1])
    if not (1 <= month <= 12):
        raise ApiError(422, "period must be in YYYY-MM form", field="period")
    return year, month


def period_bounds(period: str) -> tuple[date, date]:
    year, month = parse_period(period)
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, month + 1, 1) - timedelta(days=1)
    return start, end


def current_period() -> str:
    now = business_today()
    return f"{now.year:04d}-{now.month:02d}"


def days_between(start: date, end: date) -> int:
    return (end - start).days


def as_money_decimal(value, field: str, *, minimum: Decimal | None = Decimal("0")) -> Decimal:
    return as_decimal(value, field, places=2, minimum=minimum)


def fmt_num(value: Decimal | float | int | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)
