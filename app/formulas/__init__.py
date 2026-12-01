"""Commercial arithmetic used by the certificate capabilities.

The universal kernel owns arithmetic identities; these functions ground the
retention / delay-damages / net-due computations on the certified evaluator
rather than on ad-hoc Python.  No customer rate is written here: every rate
is an input the caller supplies from contract settings.
"""

from __future__ import annotations

from typing import Any, Dict

from app.authority import IMPROVISED
from app.cerebrum_product_kernel.formulas.evaluator import safe_eval

# Expression identities (improvised, no Store coverage) -- pure arithmetic
# over named inputs; no rate, threshold or jurisdiction figure is encoded.
RETENTION_EXPRESSION = "certified_amount * retention_rate"
DELAY_DAMAGES_EXPRESSION = "daily_rate * days_late"
NET_DUE_EXPRESSION = "assessed_value - previously_certified - deductions - retention_amount - delay_damages_amount"


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def retention_amount(certified_amount: Any, retention_rate: Any, retention_cap: Any = None,
                     previously_retained: Any = None) -> Dict[str, Any]:
    """Retention deducted on a certificate, capped by the remaining cap.

    ``improvised, no Store coverage``: the expression is a named-input
    identity; the percentage, cap and prior balance come from contract
    settings and the running ledger.
    """
    certified = _float(certified_amount)
    rate = _float(retention_rate)
    due = _float(safe_eval(RETENTION_EXPRESSION, {
        "certified_amount": certified, "retention_rate": rate,
    }))
    prior = _float(previously_retained)
    cap = _float(retention_cap)
    if cap > 0:
        remaining = cap - prior
        if remaining < 0:
            remaining = 0.0
        if due > remaining:
            due = remaining
    return {
        "retention_amount": round(due, 2),
        "ledger_balance": round(prior + due, 2),
        "label": IMPROVISED,
    }


def delay_damages(rate: Any, days_late: Any, cap: Any = None) -> Dict[str, Any]:
    """Delay damages accrued for a number of late days, capped by contract.

    ``improvised, no Store coverage``: ``rate`` is the configured per-day
    rate and ``days_late`` is computed from the tracked completion date.
    """
    daily_rate = _float(rate)
    days = _float(days_late)
    accrued = _float(safe_eval(DELAY_DAMAGES_EXPRESSION, {
        "daily_rate": daily_rate, "days_late": days,
    }))
    limit = _float(cap)
    capped = False
    if limit > 0 and accrued > limit:
        accrued = limit
        capped = True
    if accrued < 0:
        accrued = 0.0
    return {
        "accrued_amount": round(accrued, 2),
        "capped": capped,
        "label": IMPROVISED,
    }


def net_amount_due(assessed_value: Any, previously_certified: Any, deductions: Any,
                   retention_amount: Any, delay_damages_amount: Any) -> Dict[str, Any]:
    """Net amount due on a certificate after every deduction line."""
    net = _float(safe_eval(NET_DUE_EXPRESSION, {
        "assessed_value": _float(assessed_value),
        "previously_certified": _float(previously_certified),
        "deductions": _float(deductions),
        "retention_amount": _float(retention_amount),
        "delay_damages_amount": _float(delay_damages_amount),
    }))
    return {"net_amount_due": round(net, 2), "label": IMPROVISED}
