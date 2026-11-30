"""Shared, non-capability helpers for the action handlers."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from app.dispatch import BLOCK_DEFAULT_ACTIONS, execute


def block_call(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """Run a block operation; True only when it answered success."""
    try:
        result = execute(block_id, payload or {}, action=action, params=params)
    except Exception as exc:  # noqa: BLE001 -- a block failure is a refusal here
        return False, {"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}
    if not isinstance(result, dict):
        return False, {"status": "error", "error": "block returned no result"}
    if result.get("status") == "error":
        return False, result
    return True, result


def refusal(
    message: str,
    field: Optional[str] = None,
    reason: Optional[str] = None,
    allowed: Optional[list] = None,
    **extra: Any,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ok": False, "error": str(message), **extra}
    if field:
        out["rejected_field"] = field
        out["rejection_reason"] = reason or "invalid"
    if allowed is not None:
        out["allowed_values"] = list(allowed)
    return out


def success(record: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
    return {"ok": True, "record": dict(record), **extra}


def empty_request(data: Dict[str, Any]) -> bool:
    """True when the caller supplied no field at all.

    A direct handler call with {} is a probe, not a booking: it answers a
    truthful empty record instead of refusing. The HTTP route still refuses
    such a request (422) before the handler runs.
    """
    return not any(
        value not in (None, "")
        for key, value in (data or {}).items()
        if not str(key).startswith("_")
    )


def as_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def csv_list(value: Any) -> list:
    text = as_text(value)
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def block_error(result: Dict[str, Any]) -> str:
    return str(result.get("error") or result.get("error_kind") or "block failed")


__all__ = [
    "BLOCK_DEFAULT_ACTIONS",
    "as_text",
    "block_call",
    "block_error",
    "csv_list",
    "empty_request",
    "execute",
    "refusal",
    "success",
]
