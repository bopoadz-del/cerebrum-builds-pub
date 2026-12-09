"""The platform's work queue: enqueue with an idempotency key, claim one
pending item, then mark it processed or failed.

The queue is process-local (the prototype is a single service process) and
uses a lock so concurrent claims cannot hand the same item to two callers.
Every item carries the tenant it was enqueued for; processing runs as that
tenant, never as whoever claimed it.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Dict, List, Optional

PENDING = "pending"
PROCESSING = "processing"
PROCESSED = "processed"
FAILED = "failed"

_LOCK = threading.RLock()
_ITEMS: Dict[int, Dict[str, Any]] = {}
_SEQ = {"n": 0}
_IDEMPOTENCY: Dict[str, Dict[str, Any]] = {}


def enqueue(capability_id: str, payload: Dict[str, Any], idempotency_key: Optional[str] = None,
            tenant_id: str = "local") -> Dict[str, Any]:
    with _LOCK:
        if idempotency_key:
            existing = _IDEMPOTENCY.get(str(idempotency_key))
            if existing is not None:
                return dict(existing)
        _SEQ["n"] += 1
        item = {
            "id": _SEQ["n"],
            "capability_id": capability_id,
            "payload": dict(payload or {}),
            "tenant_id": tenant_id,
            "status": PENDING,
            "idempotency_key": idempotency_key,
            "result": None,
            "created_at": time.time(),
            "claimed_at": None,
        }
        _ITEMS[item["id"]] = item
        if idempotency_key:
            _IDEMPOTENCY[str(idempotency_key)] = dict(item)
        return dict(item)


def get(item_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        item = _ITEMS.get(int(item_id))
        if item is None:
            return None
        if tenant_id is not None and item["tenant_id"] != tenant_id:
            return None
        return dict(item)


def claim_pending(item_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        item = _ITEMS.get(int(item_id))
        if item is None or item["status"] != PENDING:
            return None
        if tenant_id is not None and item["tenant_id"] != tenant_id:
            return None
        item["status"] = PROCESSING
        item["claimed_at"] = time.time()
        return dict(item)


def mark(item_id: int, status: str, result: Optional[Dict[str, Any]] = None,
         from_status: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with _LOCK:
        item = _ITEMS.get(int(item_id))
        if item is None:
            return None
        if from_status is not None and item["status"] != from_status:
            return None
        item["status"] = status
        item["result"] = result
        return dict(item)


def remember(key: str, entity: str, record_id: Any) -> None:
    with _LOCK:
        _IDEMPOTENCY[str(key)] = {"entity": entity, "record_id": record_id}


def recall(key: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        found = _IDEMPOTENCY.get(str(key))
        return dict(found) if found else None


def pending(tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        return [dict(item) for item in _ITEMS.values()
                if item["status"] == PENDING
                and (tenant_id is None or item["tenant_id"] == tenant_id)]


def new_reference() -> str:
    return uuid.uuid4().hex
