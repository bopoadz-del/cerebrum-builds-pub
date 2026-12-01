"""Block input construction: defaults read from each block's own contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
_DEFAULTS: Optional[Dict[str, Optional[str]]] = None


def _declared_defaults() -> Dict[str, Optional[str]]:
    out: Dict[str, Optional[str]] = {}
    for manifest in sorted((ROOT / "vendor/blocks").glob("*/block.json")):
        block_id = manifest.parent.name
        try:
            doc = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out[block_id] = None
            continue
        action = None
        for item in doc.get("inputs") or []:
            if isinstance(item, dict) and item.get("name") == "action":
                action = item.get("default")
                break
        out[block_id] = action if isinstance(action, str) and action else None
    return out


def default_block_action(block_id: str) -> Optional[str]:
    global _DEFAULTS
    if _DEFAULTS is None:
        _DEFAULTS = _declared_defaults()
    return _DEFAULTS.get(str(block_id))


def prepare_block_input(block_id: str, payload: Dict[str, Any] | None = None, **kwargs: Any) -> Dict[str, Any]:
    data = dict(payload or {})
    data.update({k: v for k, v in kwargs.items() if v is not None})
    return {"block": block_id, "action": default_block_action(block_id), "input": data}
