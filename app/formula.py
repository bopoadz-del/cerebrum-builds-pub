"""Adapter over formula_executor.

The block works on exact decimals with half-up rounding and refuses what is missing or
out of range. The tax rate and currency come from factory_stamped.money_settings at call
time; a missing setting is answered with an error naming it, never with a figure.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from factory_stamped import store_blocks

from . import money
from .errors import unavailable


def _call_formula(**kwargs: Any) -> dict[str, Any]:
    try:
        out = store_blocks.run("formula_executor", **kwargs)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    return out if isinstance(out, dict) else {"status": "error", "error": "the formula block gave no answer"}


def _run(formula_key: str, values: dict[str, Any]) -> dict[str, Any]:
    out = _call_formula(formula_key=formula_key, input_values=values)
    if not isinstance(out, dict):
        raise unavailable("the formula block gave no answer")
    if out.get("status") != "success":
        reason = out.get("error") or out.get("missing") or "the formula was refused"
        raise unavailable(f"the calculation could not be made: {reason}")
    return out


def _figure(out: dict[str, Any], name: str) -> Decimal:
    result = out.get("result") or {}
    if name not in result:
        raise unavailable(f"the formula gave no {name}")
    return money.D(result[name])


def line_subtotal(quantity: Decimal, unit_rate: Decimal) -> Decimal:
    """quantity times unit rate, rounded half-up to the cent by the block's unit-cost formula."""
    out = _run("unit_cost_total", {"quantity": format(quantity, "f"), "unit_rate": format(unit_rate, "f")})
    return money.q2(_figure(out, "total_cost"))


def gst_and_total(subtotal: Decimal, tax_rate: Decimal) -> tuple[Decimal, Decimal]:
    """GST on top of the whole subtotal and the total, both rounded half-up to the cent."""
    out = _run("cost_plus_additions", {
        "cost": format(money.q2(subtotal), "f"),
        "rates_percent": [float(tax_rate * 100)],
        "basis": "on_cost",
    })
    gst = money.q2(_figure(out, "markup_amount"))
    total = money.q2(_figure(out, "price"))
    return gst, total


def part_payment_note(amount: Decimal) -> Decimal:
    """Normalise a part payment through the block's interim-payment formula at zero retention.

    With no retention the net payment is the gross amount; the figure is rounded to the cent.
    """
    out = _run("interim_payment", {
        "gross_valuation": format(money.q2(amount), "f"),
        "retention_percent": 0,
    })
    result = out.get("result") or {}
    if "net_payment" not in result:
        raise unavailable("the interim payment formula gave no net payment")
    return money.q2(money.D(result["net_payment"]))
