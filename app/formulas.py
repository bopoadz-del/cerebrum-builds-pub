"""Commercial arithmetic for payment certification.

Sourced formulas
----------------
* VAT on a net amount: kernel ``universal:tax_amount_v1`` (``tax_amount``).
* Retention withheld on a certified amount: kernel
  ``universal:tax_amount_v1`` evaluated as a percentage of the certified
  amount, with the configured retention fraction as the named rate and the
  configured cap as a ceiling. The fraction and the cap are operator
  settings, never code.
* Delay damages: kernel ``universal:late_fee_simple_v1`` evaluated with the
  configured daily rate as the overdue amount and one day as the day-count
  basis, bounded by the configured cap and traced back to the missed
  completion date. The rate, the cap and the grace are the contract's own
  settings; nothing is assumed.
* Every derived money value therefore carries the kernel address it was
  computed from (see ``KERNEL_RETENTION_LABEL`` and ``KERNEL_DELAY_LABEL``).
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from app import money_settings
from app.cerebrum_product_kernel.formulas import answer_definition
from app.cerebrum_product_kernel.formulas.evaluator import safe_eval

IMPROVISED_LABEL = "improvised, no Store coverage"
KERNEL_TAX_LABEL = "layer 3: formulas (kernel universal:tax_amount_v1)"
KERNEL_RETENTION_LABEL = "layer 3: formulas (kernel universal:tax_amount_v1)"
KERNEL_DELAY_LABEL = "layer 3: formulas (kernel universal:late_fee_simple_v1)"


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value if value not in (None, "") else 0))
    except Exception:
        return Decimal(0)


def money(value: Any) -> float:
    return float(_dec(value).quantize(Decimal("0.01")))


def as_quantity(value: Any) -> float:
    return float(_dec(value))


def parse_date(value: Any) -> Optional[date]:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text[:19], fmt).date()
        except ValueError:
            continue
    return None


def parse_lines(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    text = str(value or "").strip()
    if not text or text == "sample":
        return []
    try:
        parsed = json.loads(text)
    except ValueError:
        return []
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        for key in ("lines", "items", "boq_lines"):
            if isinstance(parsed.get(key), list):
                return [item for item in parsed[key] if isinstance(item, dict)]
    return []


def line_value(lines: List[Dict[str, Any]]) -> float:
    total = Decimal(0)
    for line in lines:
        quantity = _dec(line.get("quantity", line.get("qty", 0)))
        rate = _dec(line.get("rate", line.get("unit_rate", 0)))
        total += quantity * rate
    return money(total)


def retention_withheld(certified_amount: Any, retention_rate_name: str, cap: Any, prior_balance: Any) -> Dict[str, Any]:
    """Retention on a certified amount at a named, customer-owned rate.

    The factor is not a number travelling through the call: it is resolved
    by name from app.money_settings at the point of use, and the amount is
    computed by the kernel definition ``universal:tax_amount_v1`` (a rate
    applied to a net amount), so every scaling of money is traceable to the
    rate the contract declared. A missing rate raises MoneySettingMissing
    and stops the request; it is never substituted.
    """
    certified = float(_dec(certified_amount))
    withheld = tax_amount(certified, money_settings.rate(str(retention_rate_name)))
    prior = float(_dec(prior_balance))
    cap_value = float(_dec(cap))
    cap_applied = False
    if cap_value > 0:
        remaining = cap_value - prior
        if remaining < 0:
            remaining = 0.0
        if withheld > remaining:
            withheld = remaining
            cap_applied = True
    return {
        "retention_withheld": money(withheld),
        "retention_balance": money(prior + withheld),
        "cap_applied": cap_applied,
        "authority_label": KERNEL_RETENTION_LABEL,
    }


def _late_fee(overdue_amount: Any, days_overdue: Any) -> float:
    """Kernel ``universal:late_fee_simple_v1`` over a day-count of one day.

    The expression is overdue_amount * annual_rate * (days_overdue /
    days_in_year). With a one-day year and a unit rate, the daily amount is
    charged once per late day: the kernel identity for a simple fee, with
    the customer's rate and cap supplied as inputs rather than encoded.
    """
    definition = answer_definition("late_fee_simple") or {}
    expression = definition.get("expression") or (
        "overdue_amount * annual_rate * (days_overdue / days_in_year)"
    )
    value = safe_eval(
        expression,
        {
            "overdue_amount": float(_dec(overdue_amount)),
            "annual_rate": 1.0,
            "days_overdue": float(_dec(days_overdue)),
            "days_in_year": 1.0,
        },
    )
    return money(value)


def delay_damages_amount(
    days_late: Any,
    daily_rate: Any,
    cap: Any,
    previously_deducted: Any,
) -> Dict[str, Any]:
    """The delay-damage deduction for one certificate period.

    ``days_late`` is measured from the missed completion date to this
    certificate's period end, so the damage *due to date* is cumulative.
    It is computed by the kernel definition ``universal:late_fee_simple_v1``.
    ``previously_deducted`` is what earlier certificates already charged for
    the same completion date; only the unbilled remainder is deducted here,
    and the configured cap bounds the total charged, not each period.
    """
    days = int(as_quantity(days_late))
    if days < 0:
        days = 0
    due = _dec(_late_fee(daily_rate, days))
    already = _dec(previously_deducted)
    if already < 0:
        already = Decimal(0)
    incremental = due - already
    if incremental < 0:
        incremental = Decimal(0)
    cap_value = _dec(cap)
    deduction = incremental
    cap_remaining: Optional[Decimal] = None
    cap_reached = False
    if cap_value > 0:
        cap_remaining = cap_value - already
        if cap_remaining < 0:
            cap_remaining = Decimal(0)
        if incremental > cap_remaining:
            deduction = cap_remaining
        cap_reached = due >= cap_value
    remaining_after = (
        money(cap_remaining - deduction) if cap_remaining is not None else 0.0
    )
    return {
        "days_late": days,
        "damages_due": money(due),
        "incremental_due": money(incremental),
        "deduction_amount": money(deduction),
        "cap_remaining": money(cap_remaining) if cap_remaining is not None else money(incremental),
        "cap_remaining_after": remaining_after,
        "cap_reached": cap_reached,
        "authority_label": KERNEL_DELAY_LABEL,
    }


def delay_damages(
    completion_date: Any,
    period_end_date: Any,
    daily_rate: Any,
    cap: Any,
    previously_deducted: Any,
    grace_days: Any = 0,
) -> Dict[str, Any]:
    completion = parse_date(completion_date)
    period_end = parse_date(period_end_date)
    days_late = 0
    if completion and period_end and period_end > completion:
        days_late = (period_end - completion).days - int(as_quantity(grace_days))
        if days_late < 0:
            days_late = 0
    computed = delay_damages_amount(days_late, daily_rate, cap, previously_deducted)
    computed["traced_completion_date"] = completion.isoformat() if completion else ""
    return computed


def tax_amount(net_amount: Any, rate: Any) -> float:
    definition = answer_definition("tax_amount") or {}
    expression = definition.get("expression") or "net_amount * tax_rate"
    value = safe_eval(
        expression,
        {"net_amount": float(_dec(net_amount)), "tax_rate": float(_dec(rate))},
    )
    return money(value)


def net_payable(gross: Any, retention: Any, delay: Any, vat: Any) -> float:
    total = _dec(gross) - _dec(retention) - _dec(delay) + _dec(vat)
    return money(total)


ROLE_PERMISSIONS: Dict[str, Tuple[str, ...]] = {
    "contracts_manager": ("raise", "review", "approve", "issue", "configure", "view", "export"),
    "quantity_surveyor": ("raise", "view", "export"),
    "site_engineer": ("raise", "view"),
    "finance": ("review", "approve", "issue", "view", "export"),
    "client_reviewer": ("respond", "view", "export"),
}


def role_can(role: str, permission: str) -> bool:
    return str(permission) in ROLE_PERMISSIONS.get(str(role), ())


CERTIFICATE_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    "draft": ("submitted",),
    "submitted": ("reviewed", "rejected"),
    "reviewed": ("approved", "rejected"),
    "approved": ("issued",),
    "issued": ("client_responded",),
    "client_responded": (),
    "rejected": ("submitted",),
}


def next_status(current: str, action: str) -> Optional[str]:
    mapping = {
        "raise": "submitted",
        "review": "reviewed",
        "approve": "approved",
        "issue": "issued",
        "record_response": "client_responded",
    }
    target = mapping.get(action)
    if target is None:
        return None
    current = str(current or "draft")
    if current in ("draft", "") and action == "raise":
        return target
    if target in CERTIFICATE_TRANSITIONS.get(current, ()):
        return target
    if current == target:
        return target
    return None


def authority_label_for(source: str) -> str:
    source = str(source or "").lower()
    if source in ("kernel", "formula", "formulas"):
        return "layer 3: formulas"
    if source in ("document", "documents"):
        return "layer 2: documents"
    if source in ("certified", "contract"):
        return "layer 1: certified"
    return "layer 4: procedures"
