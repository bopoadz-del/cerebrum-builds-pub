"""low_stock_list: the items whose quantity is below their own reorder level.

Evaluation happens only when the list is asked for -- there is no scheduler,
watcher or notification. The reorder level is each item's own value, so a
single user sets how short is short for every item separately.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app import authority, formulas, stock

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "low_stock_list"
ENTITY = "low_stock_list"
BLOCK_IDS: list = []
BLOCK_DEFAULT_ACTIONS: Dict[str, Any] = {}
SCHEMA = "retail.stock.v1"

SCOPE = {
    "reads": ["caller input", "route-supplied current stock items"],
    "writes": ["caller output", "route-persisted low_stock_list evaluation record"],
    "never": ["schedulers", "watchers", "notifications", "prices", "multi-user roles"],
}


def _as_of(payload: Dict[str, Any]) -> str:
    raw = str(payload.get("as_of") or "").strip()
    if raw:
        return raw
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_of_date(as_of: str) -> str:
    """The calendar date the evaluation is taken as of (the timestamp's day)."""
    try:
        return datetime.fromisoformat(as_of.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return as_of[:10]


def _limit(payload: Dict[str, Any]) -> Optional[int]:
    value = payload.get("max_items")
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise stock.ValidationError("max_items must be a whole number")
    if number < 1:
        raise stock.ValidationError("max_items must be at least 1")
    return number


def handle(
    payload: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    data = dict(payload or {})
    items = list((context or {}).get("items") or [])
    try:
        limit = _limit(data)
    except stock.ValidationError as exc:
        return {"ok": False, "error": str(exc), "error_code": "invalid_input"}

    short = formulas.low_stock_rows(items, limit)
    as_of = _as_of(data)
    return {
        "ok": True,
        "action": "evaluate",
        "as_of": as_of,
        # The day the list is taken as of, and the page size that was applied:
        # both are derived from the caller's own query, not copied constants.
        "as_of_date": _as_of_date(as_of),
        "limit": limit,
        "items_checked": len(items),
        "count": len(short),
        "items": short,
        "authority": authority.label(4, formulas.AUTHORITY_NOTE),
    }
