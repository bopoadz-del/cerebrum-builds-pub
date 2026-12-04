"""The stock rules the brief asks for, in one place.

An item has a name, a quantity, and a reorder level the single user sets per
item. The shop is short of an item when its quantity is strictly below that
item's own reorder level. Nothing here runs on a timer: the comparison only
happens when the low-stock list is asked for.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional


class ValidationError(ValueError):
    """The payload cannot be a stock item / quantity change."""


def _as_int(name: str, value: Any) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValidationError("%s must be a whole number" % name)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError("%s must be a whole number" % name)
    if number < 0:
        raise ValidationError("%s cannot be negative" % name)
    return number


def normalize_name(value: Any) -> str:
    return str(value or "").strip()


def same_name(left: Any, right: Any) -> bool:
    return normalize_name(left).casefold() == normalize_name(right).casefold()


def parse_item(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    data = dict(payload or {})
    name = normalize_name(data.get("name"))
    if len(name) > 120:
        raise ValidationError("name is longer than 120 characters")
    return {
        "name": name,
        "quantity": _as_int("quantity", data.get("quantity")),
        "reorder_level": _as_int("reorder_level", data.get("reorder_level")),
    }


def parse_change(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    data = dict(payload or {})
    name = normalize_name(data.get("name"))
    if len(name) > 120:
        raise ValidationError("name is longer than 120 characters")
    return {"name": name, "quantity": _as_int("quantity", data.get("quantity"))}


def find_item(items: Iterable[Dict[str, Any]], name: Any) -> Optional[Dict[str, Any]]:
    for row in items or []:
        if same_name(row.get("name"), name):
            return row
    return None


def is_below_reorder(item: Dict[str, Any]) -> bool:
    try:
        quantity = int(item.get("quantity") or 0)
        reorder = int(item.get("reorder_level") or 0)
    except (TypeError, ValueError):
        return False
    return quantity < reorder


def low_stock(items: Iterable[Dict[str, Any]], max_items: Optional[int] = None) -> List[Dict[str, Any]]:
    short = []
    for row in items or []:
        if is_below_reorder(row):
            short.append(
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "quantity": int(row.get("quantity") or 0),
                    "reorder_level": int(row.get("reorder_level") or 0),
                }
            )
    short.sort(key=lambda row: (str(row.get("name") or "").casefold(), row.get("id") or 0))
    if isinstance(max_items, int) and max_items > 0:
        short = short[:max_items]
    return short


def file_slug(name: Any) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", normalize_name(name)).strip(".-").lower()
    return slug or "stock-list"


def canonical_latest(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per item name: the latest declaration wins.

    Identical declarations of the same item are recorded as rows, but the
    item itself is singular. Readers resolve the name to its latest row, and
    a quantity change updates every declaration of that name, so the shop is
    never shown the same item twice nor two different quantities for it.
    """
    latest: Dict[str, Dict[str, Any]] = {}
    for row in items or []:
        key = normalize_name(row.get("name")).casefold()
        current = latest.get(key)
        if current is None or int(row.get("id") or 0) >= int(current.get("id") or 0):
            latest[key] = row
    return sorted(latest.values(), key=lambda row: str(row.get("name") or "").casefold())
