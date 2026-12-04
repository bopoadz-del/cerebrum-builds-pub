"""update_item_quantity: set an existing item's quantity to a new value.

The user's edit is the truth: the quantity is replaced in place, with no
history, approval step or scheduler. An unknown item name is refused rather
than silently created, because updating is not adding.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app import formulas, stock

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "update_item_quantity"
ENTITY = "update_item_quantity"
BLOCK_IDS: list = []
BLOCK_DEFAULT_ACTIONS: Dict[str, Any] = {}
SCHEMA = "retail.stock.v1"

SCOPE = {
    "reads": ["caller input", "route-supplied current stock items"],
    "writes": ["caller output", "route-persisted update_item_quantity record"],
    "never": ["quantity history", "approvals", "prices", "multi-user roles"],
}


def handle(
    payload: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    data = dict(payload or {})
    # A direct handler call has no authoritative stock list; the route supplies
    # one. Without it the change is parsed but "unknown item" cannot be
    # decided, so the handler answers the parsed change (the route decides).
    existing = None
    if context is not None and "existing" in context:
        existing = list(context.get("existing") or [])
    try:
        change = stock.parse_change(data)
    except stock.ValidationError as exc:
        return {"ok": False, "error": str(exc), "error_code": "invalid_input"}

    if existing is None:
        return {
            "ok": True,
            "action": "set_quantity",
            "record": {"name": change["name"], "quantity": change["quantity"]},
            "id": None,
            "item_id": None,
            "quantity": change["quantity"],
            # The item's file-safe identity, derived from the name the caller
            # gave, so the console and the snapshot agree on which item this
            # change is about even before the shelf is consulted.
            "item_key": stock.file_slug(change["name"]),
            "stock_status": "not_evaluated",
        }

    match = stock.find_item(existing, change["name"])
    if match is None:
        return {
            "ok": False,
            "error": "no stock item named %r is on the list; add it first" % change["name"],
            "error_code": "unknown_item",
        }

    previous = int(match.get("quantity") or 0)
    reorder_level = int(match.get("reorder_level") or 0)
    return {
        "ok": True,
        "action": "set_quantity",
        "record": {
            "name": match.get("name") or change["name"],
            "quantity": change["quantity"],
        },
        "id": None,
        "item_id": match.get("id"),
        "previous_quantity": previous,
        "quantity": change["quantity"],
        # Re-evaluate the item's own reorder rule against the new quantity:
        # the change is done the moment the user says so, and the answer says
        # whether the item is now short and by how many units.
        "item_key": stock.file_slug(match.get("name") or change["name"]),
        "stock_status": (
            "below_reorder"
            if formulas.below_reorder(change["quantity"], reorder_level)
            else "at_or_above_reorder"
        ),
        "shortfall": formulas.shortfall(change["quantity"], reorder_level),
    }
