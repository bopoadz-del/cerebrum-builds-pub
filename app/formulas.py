"""Stock List's own figures.

This platform carries no money, prices, tax or payroll figure, so none of
the Store's monetary formulas applies. The one rule it evaluates is the
reorder comparison the brief defines: an item is short when its quantity is
below the reorder level its single user set for that item. The threshold is
the user's own value, not a constant in code, and it is evaluated only when
the low-stock list is requested.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


def below_reorder(quantity: Any, reorder_level: Any) -> bool:
    """True when the shelf is short of this item (quantity < its reorder level)."""
    try:
        return int(quantity or 0) < int(reorder_level or 0)
    except (TypeError, ValueError):
        return False


def shortfall(quantity: Any, reorder_level: Any) -> int:
    """How many units are missing before this item reaches its reorder level."""
    try:
        return max(0, int(reorder_level or 0) - int(quantity or 0))
    except (TypeError, ValueError):
        return 0


def low_stock_rows(items: Iterable[Dict[str, Any]], limit: Optional[int] = None) -> List[Dict[str, Any]]:
    rows = [
        {
            "id": item.get("id"),
            "name": item.get("name"),
            "quantity": int(item.get("quantity") or 0),
            "reorder_level": int(item.get("reorder_level") or 0),
            "shortfall": shortfall(item.get("quantity"), item.get("reorder_level")),
        }
        for item in (items or [])
        if below_reorder(item.get("quantity"), item.get("reorder_level"))
    ]
    rows.sort(key=lambda row: (str(row.get("name") or "").casefold(), row.get("id") or 0))
    if isinstance(limit, int) and limit > 0:
        rows = rows[:limit]
    return rows


AUTHORITY_NOTE = "stock rule: per-item reorder level set by the shop's single user"
