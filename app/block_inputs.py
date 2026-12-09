"""Default actions and prepared inputs per bound block.

The action a block dispatches on is read from its own ``block.json`` (or the
default its code declares); nothing here is typed from memory. Capability
handlers ask for the action by block id instead of hardcoding one.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import default_action


def default_block_action(block_id: str) -> Optional[str]:
    return default_action(block_id)


def prepare_block_input(block_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """A block's own inputs plus the ``result`` key Store kit shims read.

    Handlers that compose several blocks use this so a later step never
    receives the raw product payload without what the shim expects.
    """
    prepared = dict(payload or {})
    prepared.setdefault("result", prepared.get("reference") or "ok")
    return prepared
