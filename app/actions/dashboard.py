"""Operator dashboard widgets driven through the dashboard block."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.block_inputs import default_block_action
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "dashboard"
ENTITY = "dashboard"
BLOCK_IDS = ["dashboard"]
BLOCK_DEFAULT_ACTIONS = {"dashboard": default_block_action("dashboard")}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    answer = execute("dashboard", data, action=BLOCK_DEFAULT_ACTIONS.get("dashboard"))
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "dashboard refused"))
    result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    layout = result.get("layout") if isinstance(result.get("layout"), dict) else {}
    widgets = layout.get("widgets") or result.get("widgets") or []
    return success(
        CAPABILITY_ID, data,
        widget=data.get("widget") or "fleet_utilisation",
        layout=layout,
        widget_count=len(widgets),
        metric=data.get("metric"),
        value=data.get("value"),
    )
