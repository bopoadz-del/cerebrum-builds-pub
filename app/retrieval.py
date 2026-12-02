"""Tenant-scoped retrieval over stored records.

The corpus is whatever the tenant has stored; nothing is seeded. A query
matches records of one entity for one tenant only.
"""

from __future__ import annotations

from typing import Any

from app import store


def search(entity: str, tenant_id: str, needle: str, limit: int = 20) -> list[dict[str, Any]]:
    if not needle:
        return []
    lowered = needle.lower()
    hits: list[dict[str, Any]] = []
    for row in store.list_all(entity, tenant_id):
        blob = " ".join(str(v) for v in row.values() if v is not None).lower()
        if lowered in blob:
            hits.append(row)
            if len(hits) >= limit:
                break
    return hits
