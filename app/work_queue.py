"""Durable queue used by the kernel domain-action contract (S12)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

_ITEMS: Dict[str, Dict[str, Any]] = {}
_IDEMPOTENCY: Dict[str, str] = {}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def enqueue(capability_id: str, payload: Dict[str, Any], idempotency_key: Optional[str] = None, tenant_id: Optional[str] = None) -> Dict[str, Any]:
    if idempotency_key and idempotency_key in _IDEMPOTENCY:
        return dict(_ITEMS[_IDEMPOTENCY[idempotency_key]])
    item = {
        "id": str(uuid.uuid4().hex),
        "capability_id": str(capability_id),
        "payload": dict(payload or {}),
        "status": PENDING,
        "tenant_id": str(tenant_id or ""),
        "created_at": _now(),
    }
    _ITEMS[item["id"]] = item
    if idempotency_key:
        _IDEMPOTENCY[str(idempotency_key)] = item["id"]
    return dict(item)


def get(item_id: Any, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    item = _ITEMS.get(str(item_id))
    if item is None:
        return None
    if tenant_id is not None and item.get("tenant_id") != str(tenant_id):
        return None
    return dict(item)


def claim_pending(item_id: Any, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    item = get(item_id, tenant_id=tenant_id)
    if item is None or item.get("status") != PENDING:
        return None
    _ITEMS[str(item_id)]["status"] = PROCESSING
    return get(item_id, tenant_id=tenant_id)


def mark(item_id: Any, status: str, output: Optional[Dict[str, Any]] = None, from_status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    item = _ITEMS.get(str(item_id))
    if item is None:
        return None
    if from_status is not None and item.get("status") != from_status:
        return dict(item)
    item["status"] = str(status)
    item["output"] = dict(output or {})
    item["updated_at"] = _now()
    return dict(item)


def list_all(tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
    return [dict(item) for item in _ITEMS.values() if tenant_id is None or item.get("tenant_id") == str(tenant_id)]
