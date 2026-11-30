"""Constructed block inputs.

Capabilities never demand block-specific keys from a caller: they build
the input the locked block declares from their own fields.
"""

from __future__ import annotations

from typing import Any, Dict

from app.dispatch import BLOCK_DEFAULT_ACTIONS, default_block_action


def action_for(block_id: str, fallback: str | None = None):
    return BLOCK_DEFAULT_ACTIONS.get(block_id) or fallback


def prepare_block_input(block_id: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """A copy of the payload safe to hand a block: no None values."""
    data = {key: value for key, value in dict(payload or {}).items() if value is not None}
    data.setdefault("block", block_id)
    return data


def event_bus_step(topic: str, payload: Dict[str, Any], message: str) -> Dict[str, Any]:
    """The prepared event_bus workflow child shape (topic, payload, message)."""
    return {
        "block": "event_bus",
        "action": "publish",
        "input": {
            "topic": topic,
            "payload": dict(payload or {}),
            "message": message,
            "channel": "mcp",
            "tool": "event_bus",
        },
    }


__all__ = ["action_for", "default_block_action", "prepare_block_input", "event_bus_step"]
