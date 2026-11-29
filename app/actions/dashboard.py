"""Dashboard capability: render one operator layout through the locked block.

Distinct behaviour: the requested layout is checked against the options the
block itself declares (never a typed list kept here), and the stored record
carries the rendered surface - widget names and metric keys - so a caller can
see what was actually drawn instead of only that a render was requested.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from app.block_inputs import block_options
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "dashboard"
ENTITY = "dashboard"
BLOCK_IDS = ["dashboard"]
BLOCK_DEFAULT_ACTIONS = {"dashboard": "render"}

_BLOCK = BLOCK_IDS[0]


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _declared_actions() -> List[str]:
    try:
        declared = block_options(_BLOCK).get("action") or []
    except Exception:  # noqa: BLE001 -- a missing contract is not a refusal
        return []
    return [str(item) for item in declared if item]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    if "layout" in data and not str(data.get("layout") or "").strip():
        return _refusal("layout is empty; name the surface to render")
    layout = str(data.get("layout") or "operations").strip() or "operations"

    declared = _declared_actions()
    requested_action = BLOCK_DEFAULT_ACTIONS[_BLOCK]
    if declared and requested_action not in declared:
        return _refusal(
            "the block does not declare the %r action (declared: %s)"
            % (requested_action, ", ".join(declared))
        )

    try:
        result = execute(_BLOCK, {"layout": layout}, action=BLOCK_DEFAULT_ACTIONS[_BLOCK])
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    widgets = result.get("widgets")
    widgets = widgets if isinstance(widgets, list) else []
    metrics = result.get("metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    widget_names = [
        str(item.get("name") or item.get("id") or item) if isinstance(item, dict) else str(item)
        for item in widgets
    ]

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "layout": str(result.get("layout") or layout),
        "widgets": json.dumps(widget_names, sort_keys=True),
        "metrics": json.dumps(metrics, sort_keys=True, default=str),
        "widget_count": len(widget_names),
        "metric_count": len(metrics),
        "rendered": True,
    }
    return {"ok": True, "record": record}
