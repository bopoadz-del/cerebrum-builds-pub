"""Constructed block inputs and each block's own default action.

Nothing here demands block-specific keys from a caller. The capability's own
declared fields are wrapped into the shape its bound block reads, and a
workflow-shaped step carries the first step's result so a downstream shim
that reads input['result'] finds it.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import BLOCK_DEFAULT_ACTIONS


def default_block_action(block_id: str) -> Optional[str]:
    return BLOCK_DEFAULT_ACTIONS.get(block_id)


def prepare_block_input(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    result: Optional[Any] = None,
    **extra: Any,
) -> Dict[str, Any]:
    step: Dict[str, Any] = {"block": block_id, "input": dict(payload or {})}
    action = default_block_action(block_id)
    if action is not None:
        step["action"] = action
    if result is not None:
        step["result"] = result
        step["input"].setdefault("result", result)
    step.update(extra)
    return step


def event_bus_step(topic: str, payload: Dict[str, Any], message: str) -> Dict[str, Any]:
    """The prepared event_bus contract (channel mcp, action publish)."""
    return {
        "block": "event_bus",
        "action": "publish",
        "input": {
            "topic": str(topic),
            "payload": dict(payload or {}),
            "message": str(message),
            "channel": "mcp",
            "tool": "event_bus",
        },
    }
