"""Tenant-scoped keyword retrieval over persisted capability records.

No corpus is seeded: the surface is empty until the operator stores a
document. Every hit carries the entity and record id it came from.
"""

from __future__ import annotations

from typing import Any, Dict, List

from app import store
from app.models import MODELS


def search(tenant_id: str, query: str, limit: int = 20) -> List[Dict[str, Any]]:
    needle = str(query or "").strip().lower()
    if not needle:
        return []
    hits: List[Dict[str, Any]] = []
    for capability in MODELS:
        for row in store.list_all(capability, tenant_id=tenant_id):
            text = " ".join(str(v) for v in row.values() if v is not None).lower()
            if needle in text:
                hits.append({"capability": capability, "record_id": row.get("id"),
                             "authority": "documents", "excerpt": text[:200]})
                if len(hits) >= limit:
                    return hits
    return hits
