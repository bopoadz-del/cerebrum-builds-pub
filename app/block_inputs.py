"""Construct block inputs from a domain record.

Handlers never demand block-specific keys from a caller: those are
synthesised here. ``default_block_action`` reads the block's own contract
(block.json default, else the default its code declares), never a typed map.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

from app.dispatch import ROOT, _contract

_ACTION_PATTERNS = (
    re.compile(r"params\.get\(\"action\",\s*\"([^\"]+)\"\)"),
    re.compile(r"params\.get\(\"operation\",\s*\"([^\"]+)\"\)"),
    re.compile(r"merged\.get\(\"action\"\)\s*or\s*\"([^\"]+)\""),
    re.compile(r"merged\.get\(\"operation\"\)\s*or\s*\"([^\"]+)\""),
)


def _source_default(block_id: str) -> Optional[str]:
    path = ROOT / "vendor" / "blocks" / block_id / "block.py"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for pattern in _ACTION_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def default_block_action(block_id: str) -> Optional[str]:
    contract = _contract(block_id)
    for name in ("action", "operation"):
        value = contract.get("defaults", {}).get(name)
        if isinstance(value, str) and value:
            return value
    return _source_default(block_id)


def block_options(block_id: str) -> Dict[str, list]:
    return dict(_contract(block_id).get("options") or {})


def prepared_event_bus_step(topic: str, payload: Dict[str, Any], message: str) -> Dict[str, Any]:
    """The factory-grounded event_bus workflow step shape."""
    return {
        "block": "event_bus",
        "action": "publish",
        "input": {
            "topic": str(topic or "platform.event"),
            "payload": dict(payload or {}),
            "message": str(message or "platform event"),
            "channel": "mcp",
            "tool": "event_bus",
        },
    }


def prepare_block_input(block_id: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """Domain scalars a block accepts, derived from the capability record."""
    data = dict(record or {})
    scalars: Dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, (str, int, float, bool)) and value not in (None, ""):
            scalars[key] = value
    scalars.setdefault("reference", str(data.get("reference") or "record"))
    return scalars
