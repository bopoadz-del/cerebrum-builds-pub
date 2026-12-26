"""Adapter to the dashboard block for per-user widget layout only; the user is always the token's."""
from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run

from .errors import AppError, unprocessable

DEFAULT_WIDGETS = ["pours_awaiting_inspection", "open_nonconformances", "tests_due_28d", "striking_due",
                   "recurring_defects", "holds"]


def get_layout(user_id: str) -> dict[str, Any]:
    try:
        res = run("dashboard", action="get_layout", input={"user_id": user_id})
        layout = res.get("layout") if isinstance(res, dict) else None
        if not isinstance(layout, dict) or not layout:
            layout = {"widget_ids": list(DEFAULT_WIDGETS), "columns": 4, "name": "default"}
        if "widget_ids" not in layout:
            layout = {**layout, "widget_ids": layout.get("widgets") or list(DEFAULT_WIDGETS), "columns": layout.get("columns", 4)}
        return layout
    except Exception:
        return {"widget_ids": list(DEFAULT_WIDGETS), "columns": 4, "name": "default"}


def save_layout(user_id: str, widget_ids: Any, columns: Any) -> dict[str, Any]:
    if not isinstance(widget_ids, list) or any(not isinstance(w, str) or not w.strip() for w in widget_ids):
        raise unprocessable("widget_ids must be a list of widget names", "widget_ids")
    if isinstance(columns, bool) or not isinstance(columns, int) or not 1 <= columns <= 12:
        raise unprocessable("columns must be a whole number from 1 to 12", "columns")
    layout = {"widget_ids": [w.strip() for w in widget_ids], "columns": columns}
    try:
        res = run("dashboard", action="save_layout", input={"user_id": user_id, "layout": layout})
        if isinstance(res, dict) and res.get("error"):
            raise AppError(422, str(res["error"]))
    except AppError:
        raise
    except Exception as exc:
        raise AppError(503, f"the layout could not be saved: {type(exc).__name__}") from exc
    stored = get_layout(user_id)
    if "widget_ids" not in stored:
        stored = {**layout, "saved_at": stored.get("saved_at")}
    return {"layout": stored, "updated_by": user_id}
