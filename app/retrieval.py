"""Tenant-scoped retrieval surface (empty until the customer supplies sources).

A deterministic hash embedder and an in-process tenant index. The corpus is
never seeded: ``ingest`` is the only way in, and every chunk keeps the source
file and location it came from so an answer can cite it. No network call and
no LLM call happen here.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

_TOKEN = re.compile(r"[A-Za-z0-9_]+")
DIMENSIONS = 64


class RetrievalError(ValueError):
    pass


@dataclass
class Chunk:
    id: str
    tenant_id: str
    file: str
    location: Dict[str, Any]
    text: str
    vector: List[float] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "file": self.file,
            "location": dict(self.location or {}),
            "text": self.text,
        }


def embed(text: str) -> List[float]:
    vector = [0.0] * DIMENSIONS
    for token in _TOKEN.findall((text or "").lower()):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % DIMENSIONS
        vector[bucket] += 1.0 if digest[4] % 2 else -1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def cosine(a: List[float], b: List[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class TenantIndex:
    """One tenant's chunks. Never shared across tenants."""

    def __init__(self) -> None:
        self._chunks: Dict[str, Chunk] = {}

    def ingest(self, tenant_id: str, file: str, text: str, location: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not (text or "").strip():
            raise RetrievalError("document text is required")
        chunk_id = hashlib.sha256(
            (str(tenant_id) + "\x00" + str(file) + "\x00" + text).encode("utf-8")
        ).hexdigest()[:24]
        chunk = Chunk(
            id=chunk_id,
            tenant_id=str(tenant_id),
            file=str(file),
            location=dict(location or {}),
            text=text,
            vector=embed(text),
        )
        self._chunks[chunk_id] = chunk
        return chunk.to_dict()

    def query(self, tenant_id: str, question: str, top_k: int = 5) -> List[Dict[str, Any]]:
        vector = embed(question)
        scored = []
        for chunk in self._chunks.values():
            if chunk.tenant_id != str(tenant_id):
                continue
            scored.append((cosine(vector, chunk.vector), chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [dict(chunk.to_dict(), score=round(score, 6)) for score, chunk in scored[: max(1, int(top_k))]]

    def count(self, tenant_id: str) -> int:
        return sum(1 for c in self._chunks.values() if c.tenant_id == str(tenant_id))


_INDEXES: Dict[str, TenantIndex] = {}


def index_for(tenant_id: str) -> TenantIndex:
    tenant = str(tenant_id or "")
    if not tenant:
        raise RetrievalError("tenant_id is required")
    return _INDEXES.setdefault(tenant, TenantIndex())


def ingest(tenant_id: str, file: str, text: str, location: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return index_for(tenant_id).ingest(tenant_id, file, text, location)


def search(tenant_id: str, question: str, top_k: int = 5) -> List[Dict[str, Any]]:
    return index_for(tenant_id).query(tenant_id, question, top_k)
