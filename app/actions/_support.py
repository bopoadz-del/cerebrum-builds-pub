"""Shared response envelope helpers for capability handlers."""

from __future__ import annotations

from typing import Any, Dict, Optional


def success(capability: str, payload: Dict[str, Any], **computed: Any) -> Dict[str, Any]:
    record = dict(payload or {})
    record.update({k: v for k, v in computed.items() if v is not None})
    record.setdefault("id", None)
    return {"ok": True, "capability": capability, "record": record,
            "id": record.get("id"), "result": {"record": record}}


def refusal(capability: str, error: str, field: Optional[str] = None,
            reason: str = "rejected", allowed=None) -> Dict[str, Any]:
    body = {"ok": False, "capability": capability, "error": error}
    if field:
        body["rejected_field"] = field
        body["rejection_reason"] = reason
    if allowed is not None:
        body["allowed_values"] = list(allowed)
    return body


def unavailable(capability: str, block_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "capability": capability,
        "blocks_unavailable": [block_id],
        "settings": list(result.get("settings") or []),
    }
