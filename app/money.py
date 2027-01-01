"""Money of the shop: country, currency and tax rate from the deploy settings, and exact cent arithmetic.

The values come through factory_stamped.money_settings (PLATFORM_COUNTRY, PLATFORM_CURRENCY, PLATFORM_TAX_RATE).
Unset settings fall back to AU, AUD and 0.10 (stated in the README); an explicitly empty or malformed setting is
refused, naming the setting, and never replaced by a figure.
"""

from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

import factory_stamped.money_settings as ms

from .errors import Invalid, SettingMissing

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
DEFAULT_COUNTRY = "AU"
DEFAULT_CURRENCY = "AUD"
DEFAULT_TAX_RATE = "0.10"
MAX_MONEY = Decimal("1000000000")

COUNTRIES = {
    "AU": ("AUD", "Australia"),
}


def _explicit(name: str) -> bool:
    return name in os.environ


def country() -> str:
    if _explicit("PLATFORM_COUNTRY"):
        raw = (os.environ.get("PLATFORM_COUNTRY") or "").strip()
        if not raw:
            raise SettingMissing("PLATFORM_COUNTRY is set but empty")
        try:
            value = ms.country()
        except ms.MoneySettingMissing as exc:
            raise SettingMissing(str(exc)) from None
        if len(value) != 2 or not value.isalpha():
            raise SettingMissing(f"PLATFORM_COUNTRY must be a two-letter country code, not {raw!r}")
        return value.upper()
    return DEFAULT_COUNTRY


def currency() -> str:
    if _explicit("PLATFORM_CURRENCY"):
        raw = (os.environ.get("PLATFORM_CURRENCY") or "").strip()
        if not raw:
            raise SettingMissing("PLATFORM_CURRENCY is set but empty")
        try:
            value = ms.currency()
        except ms.MoneySettingMissing as exc:
            raise SettingMissing(str(exc)) from None
        if len(value) != 3 or not value.isalpha():
            raise SettingMissing(f"PLATFORM_CURRENCY must be a three-letter currency code, not {raw!r}")
        return value.upper()
    return DEFAULT_CURRENCY


def tax_rate() -> Decimal:
    if _explicit("PLATFORM_TAX_RATE"):
        raw = (os.environ.get("PLATFORM_TAX_RATE") or "").strip()
        if not raw:
            raise SettingMissing("PLATFORM_TAX_RATE is set but empty")
        try:
            figure = ms.tax_rate()
        except ms.MoneySettingMissing as exc:
            raise SettingMissing(str(exc)) from None
        return Decimal(str(figure))
    return Decimal(DEFAULT_TAX_RATE)


def tax_label() -> str:
    rate = tax_rate()
    percent = (rate * 100).normalize()
    return f"GST {percent:f}%"


def quantize(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def gst_of(base: Decimal) -> Decimal:
    rate = tax_rate()
    return quantize((Decimal(base) * rate).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def as_decimal(value: Any, field: str = "amount") -> Decimal:
    """A money figure from what a person typed: 12.50, 12.5 or 12. Refused when it is not one."""
    if value is None:
        raise Invalid(f"{field} is required", field=field)
    if isinstance(value, bool):
        raise Invalid(f"{field} must be an amount of money, such as 12.50", field=field)
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, float):
        dec = Decimal(str(value))
    elif isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 20:
            raise Invalid(f"{field} must be an amount of money, such as 12.50", field=field)
        text = text.replace("$", "").replace(",", "").strip()
        try:
            dec = Decimal(text)
        except (InvalidOperation, ValueError):
            raise Invalid(f"{field} must be an amount of money, such as 12.50", field=field) from None
    else:
        raise Invalid(f"{field} must be an amount of money, such as 12.50", field=field)
    if not dec.is_finite():
        raise Invalid(f"{field} must be an amount of money, such as 12.50", field=field)
    if dec < 0:
        raise Invalid(f"{field} cannot be less than zero", field=field)
    if dec > MAX_MONEY:
        raise Invalid(f"{field} is too large", field=field)
    if dec.as_tuple().exponent < -2 and dec != dec.quantize(CENT):
        raise Invalid(f"{field} has more than two decimal places", field=field)
    return quantize(dec)


def text(value: Any) -> str:
    """A money figure as the product shows it: two decimals, plain text."""
    if value is None:
        return "0.00"
    if isinstance(value, str):
        try:
            value = Decimal(value)
        except (InvalidOperation, ValueError):
            return value
    return f"{quantize(Decimal(value)):.2f}"


def to_store(value: Decimal | None) -> Decimal | None:
    return None if value is None else quantize(value)
