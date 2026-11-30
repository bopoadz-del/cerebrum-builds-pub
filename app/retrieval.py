"""Tenant-scoped document retrieval over content-addressed records.

No corpus is seeded: the store is empty until the tenant supplies
documents. Search is a lexical match over the tenant's own documents and
every hit carries its source id.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List


def _root() -> Path:
    return Path(os.getenv("STORAGE_PATH") or ".") / "retrieval"


def _file(tenant_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in tenant_id) or "local"
    return _root() / (safe + ".jsonl")


def ingest(tenant_id: str, text: str, source: str = "supplied") -> Dict[str, Any]:
    if not tenant_id:
        raise ValueError("tenant_id is required")
    body = str(text or "")
    if not body.strip():
        raise ValueError("document text is required")
    document_id = hashlib.sha256(body.encode("utf-8")).hexdigest()
    path = _file(tenant_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"id": document_id, "text": body, "source": source}) + "\n")
    return {"document_id": document_id, "source": source, "bytes": len(body.encode("utf-8"))}


def documents(tenant_id: str) -> List[Dict[str, Any]]:
    path = _file(tenant_id)
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def query(tenant_id: str, question: str, limit: int = 5) -> Dict[str, Any]:
    needle = str(question or "").strip().lower()
    hits = [
        {"document_id": doc["id"], "source": doc.get("source"), "text": doc.get("text")}
        for doc in documents(tenant_id)
        if needle and needle in str(doc.get("text") or "").lower()
    ][: max(1, int(limit))]
    return {
        "hits": hits,
        "count": len(hits),
        "authority": "documents",
        "label": "layer:documents",
        "corpus": "tenant-supplied" if hits else "empty",
    }
