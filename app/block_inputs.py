"""Block input construction.

A Store block's action is read from its own contract (``block.json``), never
typed in from memory, and never placed inside the payload dict.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
BLOCKS_ROOT = ROOT / "vendor" / "blocks"


def block_meta(block_id: str) -> Dict[str, Any]:
    try:
        return json.loads((BLOCKS_ROOT / block_id / "block.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _contract_action(block_id: str) -> Optional[str]:
    for entry in block_meta(block_id).get("inputs", []) or []:
        if isinstance(entry, dict) and entry.get("name") in ("action", "operation"):
            default = entry.get("default")
            if default:
                return str(default)
            options = entry.get("options") or []
            if options:
                return str(options[0])
    return None


BLOCK_DEFAULT_ACTIONS: Dict[str, Optional[str]] = {
    block_id: _contract_action(block_id)
    for block_id in ("audit", "auth", "billing", "code", "config", "construction", "notification", "review", "team")
}


def default_block_action(block_id: str) -> Optional[str]:
    return BLOCK_DEFAULT_ACTIONS.get(block_id)


def prepare_block_input(block_id: str, record: Dict[str, Any], action: Optional[str] = None) -> Dict[str, Any]:
    """A block invocation envelope whose action travels as a keyword."""
    payload = dict(record or {})
    return {"input": payload, "action": action if action is not None else default_block_action(block_id)}
