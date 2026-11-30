"""Kernel formula coverage for quoting and receivables.

Numbers come from the kernel definition's own expression; the caller sees
the address and authority tier that produced them.
"""

from __future__ import annotations

from typing import Any, Dict

from app import money_settings
from app.cerebrum_product_kernel.formulas import answer_definition
from app.cerebrum_product_kernel.formulas.evaluator import MissingInput, safe_eval

KERNEL = {
    "tax_amount": "tax_amount",
    "proration": "proration",
    "straight_line_depreciation": "straight_line_depreciation",
    "receivables_aging_buckets": "receivables_aging_buckets",
    "gross_from_net": "gross_from_net",
    "net_from_gross": "net_from_gross",
}


def definition(name: str) -> Dict[str, Any]:
    ident = KERNEL.get(name, name)
    row = answer_definition(ident)
    if row is None:
        raise KeyError(f"no kernel definition for {ident}")
    return row


def compute(name: str, variables: Dict[str, float]) -> Dict[str, Any]:
    row = definition(name)
    value = safe_eval(row.get("expression", ""), variables)
    return {
        "value": value,
        "address": row.get("address"),
        "tier": row.get("tier"),
        "authority": "formulas",
        "label": f"kernel {row.get('tier')} {row.get('address')}",
    }


def gst(net_amount: float, rate: float = None) -> Dict[str, Any]:
    rate = money_settings.tax_rate() if rate is None else rate
    return compute("tax_amount", {"net_amount": float(net_amount), "tax_rate": float(rate)})


def quote_totals(net_amount: float, inclusive: bool = False) -> Dict[str, Any]:
    rate = money_settings.tax_rate()
    if inclusive:
        net = compute("net_from_gross", {"gross_amount": float(net_amount), "tax_rate": rate})
        total = float(net_amount)
        return {"net": net["value"], "gst": total - net["value"], "total": total,
                "label": net["label"]}
    tax = compute("tax_amount", {"net_amount": float(net_amount), "tax_rate": rate})
    return {"net": float(net_amount), "gst": tax["value"],
            "total": float(net_amount) + tax["value"], "label": tax["label"]}
