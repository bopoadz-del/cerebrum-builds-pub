"""Declared block defaults and prepared block inputs.

``BLOCK_DEFAULT_ACTIONS`` is read from the bound blocks themselves: the
block.json ``action`` (or ``operation``) default first, then the default the
block source declares with ``params.get("action", ...)``, then the first
action the source compares against. A block that reads no action takes none.
Nothing here is typed from memory or from another product.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

_ROOT = Path(__file__).resolve().parents[1]

_BLOCKS = [
    "audit",
    "auth",
    "code",
    "config",
    "database",
    "email",
    "image",
    "notification",
    "webhook",
]

_ACTION_DEFAULT = re.compile(r"params\.get\(\s*[\"']action[\"']\s*,\s*[\"']([^\"']+)[\"']\s*\)")
_OPERATION_DEFAULT = re.compile(r"params\.get\(\s*[\"']operation[\"']\s*,\s*[\"']([^\"']+)[\"']\s*\)")
_FIRST_COMPARE = re.compile(r"action\s*==\s*[\"']([^\"']+)[\"']")


def _json_default(block_id: str) -> Optional[str]:
    path = _ROOT / "vendor" / "blocks" / block_id / "block.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for item in data.get("inputs") or []:
        if str((item or {}).get("name")) in ("action", "operation"):
            default = (item or {}).get("default")
            if isinstance(default, str) and default.strip():
                return default.strip()
    return None


def _source_default(block_id: str) -> Optional[str]:
    path = _ROOT / "vendor" / "cerebrum" / "blocks" / f"{block_id}.py"
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for pattern in (_ACTION_DEFAULT, _OPERATION_DEFAULT):
        match = pattern.search(source)
        if match:
            return match.group(1)
    match = _FIRST_COMPARE.search(source)
    return match.group(1) if match else None


def _default_for(block_id: str) -> Optional[str]:
    return _json_default(block_id) or _source_default(block_id)


BLOCK_DEFAULT_ACTIONS: Dict[str, Optional[str]] = {b: _default_for(b) for b in _BLOCKS}


def default_block_action(block_id: str) -> Optional[str]:
    return BLOCK_DEFAULT_ACTIONS.get(str(block_id))


def prepare_block_input(block_id: str, payload: Optional[Dict[str, Any]] = None, **extra: Any) -> Dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("topic", str(data.get("event") or data.get("name") or "platform.event"))
    data.setdefault("message", str(data.get("message") or data.get("event") or "platform event"))
    data.setdefault("channel", "mcp")
    data.setdefault("tool", str(block_id))
    data.update(extra)
    return data
