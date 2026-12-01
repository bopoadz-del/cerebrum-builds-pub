"""Read every block's own contract, so dispatch never types an action from memory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

_BLOCK_ROOT = Path(__file__).resolve().parents[1] / "vendor" / "blocks"


def block_manifest(block_id: str) -> Dict[str, Any]:
    path = _BLOCK_ROOT / block_id / "block.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def default_block_action(block_id: str) -> Optional[str]:
    """The ``action``/``operation`` default the block itself declares."""
    for item in block_manifest(block_id).get("inputs") or []:
        if not isinstance(item, dict):
            continue
        if item.get("name") in ("action", "operation") and item.get("default"):
            return str(item["default"])
    return None


def declares_action(block_id: str) -> bool:
    return any(
        isinstance(item, dict) and item.get("name") in ("action", "operation")
        for item in block_manifest(block_id).get("inputs") or []
    )


BLOCK_DEFAULT_ACTIONS: Dict[str, Optional[str]] = {
    block_id: default_block_action(block_id)
    for block_id in (
        "audit", "auth", "code", "education_v2", "image", "ocr", "pdf",
        "program_engine", "skills", "storage", "validation", "version", "web",
    )
}
