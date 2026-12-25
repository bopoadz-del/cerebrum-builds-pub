"""Exact Decimal money helpers and the platform money settings.

Country, currency and tax rate are read from factory_stamped.money_settings at the moment
they are needed. A missing or invalid setting is answered with an error naming the setting,
never with an invented figure.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from factory_stamped.money_settings import MoneySettingMissing

from . import config
from .errors import ProductError, unavailable

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")


def D(value: Any) -> Decimal:
    """A Decimal from a request value or a stored value, without binary float surprises."""
    if isinstance(value, Decimal):
        return value
    if value is None or isinstance(value, bool):
        raise InvalidOperation("not a number")
    return Decimal(str(value).strip())


def q2(value: Any) -> Decimal:
    return D(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def q4(value: Any) -> Decimal:
    return D(value).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def money_str(value: Any) -> str:
    return format(q2(value), "f")


def num(value: Any) -> float | None:
    """A JSON number for a reply: two decimal places at most."""
    if value is None:
        return None
    return float(q2(value))


def num_or_none(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _setting(call, env_name: str):
    try:
        return call()
    except MoneySettingMissing as exc:
        raise unavailable(f"{env_name} is not set: {exc}") from exc


def country() -> str:
    return _setting(config.platform_country, "PLATFORM_COUNTRY")


def currency() -> str:
    value = _setting(config.platform_currency, "PLATFORM_CURRENCY")
    if not value:
        raise unavailable("PLATFORM_CURRENCY is not set")
    return value


def tax_rate() -> Decimal:
    raw = _setting(lambda: config.platform_tax_rate(), "PLATFORM_TAX_RATE")
    try:
        rate = Decimal(raw)
    except InvalidOperation:
        raise unavailable(f"PLATFORM_TAX_RATE is not a number: {raw!r}")
    if rate < 0 or rate > 1:
        raise unavailable("PLATFORM_TAX_RATE must be a fraction from 0 to 1 (0.10 is 10 per cent)")
    return rate


def require_aud() -> str:
    """Fleet101 prices in AUD; the platform currency setting must say AUD."""
    cur = currency()
    if cur.upper() != "AUD":
        raise ProductError(409, f"PLATFORM_CURRENCY is {cur}; Fleet101 prices in AUD")
    return cur


def require_contract_locale() -> str:
    """Contract views enforce both deploy money settings: AUD prices and an Australian place of business."""
    cur = require_aud()
    place = country()
    if place.strip().upper() not in ("AU", "AUS", "AUSTRALIA"):
        raise ProductError(409, f"PLATFORM_COUNTRY is {place}; Fleet101 operates in Australia")
    return cur
