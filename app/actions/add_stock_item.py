"""add_stock_item: put an item on the shop's stock list.

The name, the opening quantity and the reorder level are the single user's
own values. A name that already exists is never forked into a second row:
the same values are an idempotent repeat, different values are refused so the
quantity of one item cannot live in two places.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app import formulas, stock

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "add_stock_item"
ENTITY = "add_stock_item"
BLOCK_IDS: list = []
BLOCK_DEFAULT_ACTIONS: Dict[str, Any] = {}
SCHEMA = "retail.stock.v1"

SCOPE = {
    "reads": ["caller input"],
    "writes": ["caller output", "route-persisted add_stock_item record"],
    "never": ["prices", "payments", "currency", "tax", "multi-user roles"],
}


def handle(
    payload: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    data = dict(payload or {})
    existing = list((context or {}).get("existing") or [])
    try:
        item = stock.parse_item(data)
    except stock.ValidationError as exc:
        return {"ok": False, "error": str(exc), "error_code": "invalid_input"}

    # The item's own evaluation of the reorder rule, computed from the values
    # the user just gave: a new item is either already below its reorder level
    # or not, and the shortfall says by how many units. The key is the stable
    # file-safe identity the local snapshot and the console use for the item.
    evaluation = {
        "item_key": stock.file_slug(item["name"]),
        "stock_status": (
            "below_reorder"
            if formulas.below_reorder(item["quantity"], item["reorder_level"])
            else "at_or_above_reorder"
        ),
        "shortfall": formulas.shortfall(item["quantity"], item["reorder_level"]),
    }

    match = stock.find_item(existing, item["name"])
    if match is not None:
        same = (
            int(match.get("quantity") or 0) == item["quantity"]
            and int(match.get("reorder_level") or 0) == item["reorder_level"]
        )
        if not same:
            return {
                "ok": False,
                "duplicate": True,
                "error": "an item named %r already exists with a different quantity or reorder level"
                % item["name"],
                "error_code": "duplicate_item",
                "existing_id": match.get("id"),
            }
        # The same declaration again: it agrees with the item on the list, so
        # it is recorded as a fresh declaration of the same values. Every
        # reader resolves an item by name to its latest declaration, and a
        # quantity change updates every declaration of that name, so the
        # quantity is never forked.
        return {
            "ok": True,
            "duplicate": True,
            "action": "reaffirm",
            "record": {
                "name": item["name"],
                "quantity": item["quantity"],
                "reorder_level": item["reorder_level"],
            },
            "id": None,
            **evaluation,
        }

    return {
        "ok": True,
        "duplicate": False,
        "action": "create",
        "record": {
            "name": item["name"],
            "quantity": item["quantity"],
            "reorder_level": item["reorder_level"],
        },
        "id": None,
        **evaluation,
    }
