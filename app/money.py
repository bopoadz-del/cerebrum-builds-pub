"""Exact configured-currency arithmetic to the fils.

Settings come from factory_stamped.money_settings: country(), currency(),
tax_rate() and rate(). Stated defaults: AE, AED, 0.05 VAT.
Booked days are computed once here: (to_date - from_date).days + 1.
VAT is half-up rounded once on the exact VAT amount, on the hire net and on
the late fee net only: never on the deposit, never on damage, never on a
deposit given back.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app import config
from factory_stamped import money_settings
from factory_stamped.money_settings import MoneySettingMissing

TWO = Decimal("0.01")
ZERO = Decimal("0.00")
_AMOUNT = re.compile(r"^[+-]?\d+(\.\d+)?$")


class MoneySettingError(ValueError):
    """A money setting the operator owns is missing or unusable."""

    def __init__(self, setting: str) -> None:
        name = str(setting).split(" is not set")[0].strip() or "PLATFORM_TAX_RATE"
        super().__init__(f"{name} is not set")
        self.setting = name


def country() -> str:
    config.apply_platform_defaults()
    try:
        return money_settings.country()
    except MoneySettingMissing as exc:
        raise MoneySettingError(str(exc)) from exc


def currency() -> str:
    config.apply_platform_defaults()
    try:
        return money_settings.currency()
    except MoneySettingMissing as exc:
        raise MoneySettingError(str(exc)) from exc


def tax_rate() -> Decimal:
    config.apply_platform_defaults()
    try:
        return Decimal(str(money_settings.tax_rate()))
    except MoneySettingMissing as exc:
        raise MoneySettingError(str(exc)) from exc
    except (InvalidOperation, ValueError) as exc:
        raise MoneySettingError("PLATFORM_TAX_RATE") from exc


def money_context() -> dict:
    return {"country": country(), "currency": currency(), "tax_rate": tax_rate()}


def fmt(amount: Decimal | None) -> str | None:
    if amount is None:
        return None
    return format(Decimal(amount).quantize(TWO, rounding=ROUND_HALF_UP), "f")


def dec(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if value is None:
        return ZERO
    return Decimal(str(value))


def parse_amount(value, field: str, allow_zero: bool = False) -> Decimal:
    """A positive exact amount in the configured currency with at most two decimals."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field} is required and must be an amount in {currency()}")
    if isinstance(value, Decimal):
        amount = value
    elif isinstance(value, int):
        amount = Decimal(value)
    elif isinstance(value, float):
        amount = Decimal(str(value))
    elif isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text or not _AMOUNT.fullmatch(text):
            raise ValueError(f"{field} must be a number in {currency()} with at most two decimals, not {value!r}")
        try:
            amount = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"{field} must be a number in {currency()}")
    else:
        raise ValueError(f"{field} must be an amount in {currency()}")
    if amount != amount.quantize(TWO):
        raise ValueError(f"{field} must have no more than two decimals")
    if allow_zero:
        if amount < 0:
            raise ValueError(f"{field} must be zero or more")
    elif amount <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return amount.quantize(TWO)


def vat_of(net: Decimal) -> Decimal:
    """Half-up VAT in the configured currency, rounded once on the exact amount."""
    return (dec(net) * tax_rate()).quantize(TWO, rounding=ROUND_HALF_UP)


def with_vat(net: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    net = dec(net).quantize(TWO)
    vat = vat_of(net)
    return net, vat, (net + vat).quantize(TWO)


def booked_days(from_date: date, to_date: date) -> int:
    """Booked days, computed once: (to_date - from_date).days + 1."""
    return (to_date - from_date).days + 1


def late_days_for(due_date: date, end_date: date) -> int:
    """Each day after the booked to date up to and including end_date is one late day."""
    days = (end_date - due_date).days
    return days if days > 0 else 0


def cap_waiver(requested: Decimal | None, late_net: Decimal) -> Decimal:
    """The applied amount is the lesser of the approved request and the late net standing."""
    if requested is None:
        return ZERO
    amount = dec(requested)
    if amount <= ZERO or late_net <= ZERO:
        return ZERO
    return min(amount, late_net).quantize(TWO)


def hire_figures(
    *,
    hand_out_date: date,
    due_date: date,
    daily_price: Decimal,
    deposit_taken: Decimal,
    return_date: date | None,
    status: str,
    lost_date: date | None,
    today: date,
    waiver_requested: Decimal | None,
    damage_total: Decimal,
    settlement: dict | None = None,
    owed_paid: Decimal = ZERO,
    owed_written_off: Decimal = ZERO,
) -> dict:
    """Every figure of one hire from its effective inputs (the last correction counts)."""
    price = dec(daily_price).quantize(TWO)
    deposit = dec(deposit_taken).quantize(TWO)
    days = booked_days(hand_out_date, due_date)
    if days < 0:
        days = 0
    hire_net, hire_vat, hire_total = with_vat(price * Decimal(days))
    if status == "closed_lost" and lost_date is not None:
        end = lost_date
    elif return_date is not None:
        end = return_date
    elif status in ("closed", "settled", "returned", "awaiting_check") and settlement is not None:
        end = settlement.get("_end") or due_date
    else:
        end = today
    late_days = late_days_for(due_date, end)
    late_fee_net, late_fee_vat, late_fee_total = with_vat(price * Decimal(late_days))
    waived = cap_waiver(waiver_requested, late_fee_net)
    damage = dec(damage_total).quantize(TWO)
    total_charges = (hire_total + late_fee_total - waived + damage).quantize(TWO)

    if settlement is not None:
        refunded = dec(settlement.get("deposit_refunded_amount")).quantize(TWO)
        # The deposit was given back once.  A later charge is owed; the refunded
        # amount is never clawed back.
        owed_amount = (total_charges - deposit + refunded).quantize(TWO)
        if owed_amount < ZERO:
            owed_amount = ZERO
        refund_due = (deposit - total_charges).quantize(TWO)
        if refund_due < ZERO:
            refund_due = ZERO
        # Before any post-close change, owed_amount equals the settled owed.
        owed_remaining = (owed_amount - dec(owed_paid) - dec(owed_written_off)).quantize(TWO)
        if owed_remaining < ZERO:
            owed_remaining = ZERO
    else:
        refunded = ZERO
        refund_due = (deposit - total_charges).quantize(TWO)
        if refund_due < ZERO:
            refund_due = ZERO
        owed_amount = (total_charges - deposit).quantize(TWO)
        if owed_amount < ZERO:
            owed_amount = ZERO
        owed_remaining = owed_amount

    return {
        "hire_days": days,
        "hire_net": hire_net,
        "hire_vat": hire_vat,
        "hire_total": hire_total,
        "late_days": late_days,
        "late_fee_net": late_fee_net,
        "late_fee_vat": late_fee_vat,
        "late_fee_total": late_fee_total,
        "waived_amount": waived,
        "damage_total": damage,
        "total_charges": total_charges,
        "deposit_taken_amount": deposit,
        "deposit_refund_due": refund_due,
        "deposit_refunded_amount": refunded,
        "owed_amount": owed_amount,
        "owed_remaining": owed_remaining,
    }


def half_of(amount: Decimal) -> Decimal:
    return (dec(amount) / Decimal(2)).quantize(TWO, rounding=ROUND_HALF_UP)


def remaining_after_paid(total: Decimal, paid: Decimal) -> Decimal:
    rest = (dec(total) - dec(paid)).quantize(TWO)
    return rest if rest > ZERO else ZERO
