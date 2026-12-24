"""Exact Decimal AED money validation and calculation for Handy.

Every rate and the currency come from ``factory_stamped/money_settings.py`` at
call time; a missing or invalid setting raises ``MoneySettingMissing`` (or its
subclass) which the HTTP layer answers with an error naming the setting and
never with a figure.  No float arithmetic is used anywhere in this module.
"""

from __future__ import annotations

import re
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from factory_stamped import money_settings  # noqa: E402

TWOPLACES = Decimal("0.01")
ZERO = Decimal("0.00")
MAX_AMOUNT = Decimal("10000000.00")  # sane bound: 10 million AED
ROUNDING_RULE = "ROUND_HALF_UP to the fils (2 decimal places)"
_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


class MoneyError(ValueError):
    """A money value was refused; carries the field and a named reason."""

    def __init__(self, field: str, reason: str):
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


def currency() -> str:
    """The product currency from the deploy environment (AED for Handy)."""
    return money_settings.currency()


def country() -> str:
    """The product country from the deploy environment (AE for Handy)."""
    return money_settings.country()


def tax_rate() -> Decimal:
    """VAT rate as an exact Decimal fraction (0.05 is 5 per cent)."""
    return Decimal(str(money_settings.tax_rate()))


def platform_fee_rate() -> Decimal:
    """Platform commission rate from PLATFORM_RATE_PLATFORM_FEE."""
    return Decimal(str(money_settings.rate("platform_fee")))


def round_fils(value: Decimal) -> Decimal:
    return value.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def to_decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or value is None:
        raise InvalidOperation
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise InvalidOperation
        return Decimal(str(value))
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        text = value.strip()
        if not _NUMBER_RE.match(text):
            raise InvalidOperation
        return Decimal(text)
    raise InvalidOperation


def parse_money(value, field: str, *, positive: bool = True, allow_zero: bool = False,
                max_amount: Decimal = MAX_AMOUNT) -> Decimal:
    """Validate one AED amount and return an exact 2-decimal Decimal."""
    if value is None or (isinstance(value, str) and not value.strip()):
        raise MoneyError(field, "is required")
    if isinstance(value, bool):
        raise MoneyError(field, "must be a number in AED")
    try:
        amount = to_decimal(value)
    except (InvalidOperation, ValueError, TypeError):
        raise MoneyError(field, f"must be a valid number, not {value!r}")
    if not amount.is_finite():
        raise MoneyError(field, "must be a finite number")
    if amount < 0:
        raise MoneyError(field, "must not be negative")
    if amount == 0 and positive and not allow_zero:
        raise MoneyError(field, "must be greater than zero")
    normalized = amount.normalize()
    if normalized.as_tuple().exponent < -2:
        raise MoneyError(field, "must have no more than two decimal places (fils)")
    if amount > max_amount:
        raise MoneyError(field, f"must not exceed {max_amount:.2f} AED")
    return amount.quantize(TWOPLACES)


def validate_currency(value, field: str = "currency") -> str:
    expected = currency()
    if value is None or (isinstance(value, str) and not value.strip()):
        raise MoneyError(field, "is required")
    if not isinstance(value, str):
        raise MoneyError(field, f"must be {expected}")
    text = value.strip()
    if text != expected:
        raise MoneyError(field, f"must be {expected}, not {text!r}")
    return text


def quote(price: Decimal, tax_inclusive: bool = False) -> dict:
    """Compute the frozen figures for an agreed job price.

    Exclusive price (default): VAT is charged on the whole price on top of it,
    the platform fee is on the job price, the customer pays price + VAT and the
    contractor receives price - fee.
    Inclusive price (customer states it already carries tax): VAT is the portion
    of the whole price, the platform fee is on the job price, the customer pays
    the price and the contractor receives price - fee - VAT.
    """
    price = round_fils(Decimal(price))
    fee_rate = platform_fee_rate()
    vat_rate = tax_rate()
    cur = currency()
    ctry = country()
    fee = round_fils(price * fee_rate)
    if tax_inclusive:
        vat = round_fils(price - (price / (Decimal("1") + vat_rate)))
        net = round_fils(price - fee - vat)
        hold_total = price
    else:
        vat = round_fils(price * vat_rate)
        net = round_fils(price - fee)
        hold_total = round_fils(price + vat)
    _check_identity(price, fee, vat, net, hold_total, tax_inclusive)
    return {
        "agreed_price_aed": price,
        "fee_aed": fee,
        "vat_aed": vat,
        "contractor_net_aed": net,
        "hold_total_aed": hold_total,
        "currency": cur,
        "country": ctry,
        "tax_inclusive": bool(tax_inclusive),
        "fee_rate": fee_rate,
        "tax_rate": vat_rate,
        "rounding_rule": ROUNDING_RULE,
    }


def adjustment_deltas(delta_price: Decimal, tax_inclusive: bool = False) -> dict:
    """Fee, VAT and net on a price delta (used by invoice corrections)."""
    delta = round_fils(Decimal(delta_price))
    fee_rate = platform_fee_rate()
    vat_rate = tax_rate()
    fee = round_fils(delta * fee_rate)
    if tax_inclusive:
        vat = round_fils(delta - (delta / (Decimal("1") + vat_rate)))
        net = round_fils(delta - fee - vat)
    else:
        vat = round_fils(delta * vat_rate)
        net = round_fils(delta - fee)
    return {"delta_price": delta, "adjustment_fee": fee, "adjustment_vat": vat,
            "adjustment_net": net}


def _check_identity(price: Decimal, fee: Decimal, vat: Decimal, net: Decimal,
                    hold_total: Decimal, tax_inclusive: bool) -> None:
    expected_total = price if tax_inclusive else price + vat
    if round_fils(net + fee + vat) != round_fils(expected_total):
        raise MoneyError("totals", "internal totals check failed: net + fee + VAT does not equal the held total")
    if round_fils(hold_total) != round_fils(expected_total):
        raise MoneyError("totals", "internal totals check failed: hold total does not equal the agreed price and VAT")


def format_amount(value: Decimal | str | None) -> str:
    if value is None:
        return ""
    return f"{round_fils(Decimal(str(value))):.2f}"
