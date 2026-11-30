"""Constructed block inputs and the action each Store block declares.

The action is read from the block's own block.json (or its code's
default), never typed from memory.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
BLOCKS = ROOT / "vendor" / "blocks"

_CACHE: Dict[str, dict] = {}


def block_meta(block_id: str) -> dict:
    if block_id not in _CACHE:
        path = BLOCKS / block_id / "block.json"
        try:
            _CACHE[block_id] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _CACHE[block_id] = {}
    return _CACHE[block_id]


def default_block_action(block_id: str) -> Optional[str]:
    meta = block_meta(block_id)
    for item in meta.get("inputs") or []:
        if item.get("name") in ("action", "operation"):
            value = item.get("default")
            if isinstance(value, str) and value:
                return value
    return None


def build_input(block_id: str, payload: Optional[dict] = None) -> Dict[str, Any]:
    """A block input constructed from the caller's record and the block spec."""
    data = dict(payload or {})
    action = default_block_action(block_id)
    if action:
        data.setdefault("action", action)
    return data


LOCKED_BLOCKS = [
    "audit", "auth", "capture", "construction", "dashboard", "email",
    "estate_maintenance", "estate_registry", "google_drive", "insurance",
    "search", "voice",
]
BLOCK_DEFAULT_ACTIONS = {bid: default_block_action(bid) for bid in LOCKED_BLOCKS}
