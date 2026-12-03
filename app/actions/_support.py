"""Shared helpers for capability handlers. Not a capability module."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional


def ok(record: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "record": record, "id": record.get("id")}


def refuse(error: Any, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": str(error), "record": None, "id": None, **extra}


def block_failed(result: Any) -> Optional[str]:
    if not isinstance(result, dict):
        return "block returned no answer"
    if result.get("status") == "error" or result.get("ok") is False:
        return str(result.get("error") or "block refused")
    return None


def text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


def number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def integer(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def boolean(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("true", "1", "yes", "y", "on")


def as_json(value: Any, default: Any = None) -> Any:
    if isinstance(value, (dict, list)):
        return value
    text_value = str(value or "").strip()
    if not text_value:
        return [] if default is None else default
    try:
        return json.loads(text_value)
    except ValueError:
        return [] if default is None else default


def trail(value: Any) -> List[Dict[str, Any]]:
    parsed = as_json(value, [])
    return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []


def settings_of(payload: Dict[str, Any]) -> Dict[str, Any]:
    value = payload.get("settings")
    return dict(value) if isinstance(value, dict) else {}
