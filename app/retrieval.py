"""Content-addressed retrieval over operator-supplied documents.

Documents are immutable: the SHA-256 of the raw bytes is the id, a corrected
document is a new version, and the old version stays. Nothing is seeded.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_DOCUMENTS: Dict[str, Dict[str, Any]] = {}
_ORDER: List[str] = []
AUTHORITY_LABEL = "2 documents"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ingest(text: str, title: str = "", tenant_id: str = "local") -> Dict[str, Any]:
    raw = str(text or "").encode("utf-8")
    if not raw.strip():
        raise ValueError("document text is empty")
    digest = hashlib.sha256(raw).hexdigest()
    # The id is content-addressed *within* a tenant: identical bytes supplied
    # by another tenant must not resolve to this tenant's document.
    doc_id = hashlib.sha256(
        (str(tenant_id) + "\x00" + digest).encode("utf-8")
    ).hexdigest()
    if doc_id not in _DOCUMENTS:
        _DOCUMENTS[doc_id] = {
            "id": doc_id,
            "content_digest": digest,
            "title": str(title or "untitled"),
            "text": str(text),
            "tenant_id": str(tenant_id),
            "authority": AUTHORITY_LABEL,
            "created_at": _now(),
        }
        _ORDER.append(doc_id)
    return dict(_DOCUMENTS[doc_id])


def _tokens(text: str) -> set:
    return {token for token in re.findall(r"[a-z0-9]+", str(text).lower()) if len(token) > 2}


def query(text: str, tenant_id: str = "local", limit: int = 5) -> Dict[str, Any]:
    needle = _tokens(text)
    scored = []
    for doc_id in _ORDER:
        document = _DOCUMENTS[doc_id]
        if document.get("tenant_id") != str(tenant_id):
            continue
        overlap = needle.intersection(_tokens(document.get("text") or ""))
        if needle and not overlap:
            continue
        scored.append((len(overlap), document))
    scored.sort(key=lambda item: item[0], reverse=True)
    hits = [
        {
            "document_id": document["id"],
            "title": document["title"],
            "excerpt": (document.get("text") or "")[:400],
            "authority": AUTHORITY_LABEL,
            "score": score,
        }
        for score, document in scored[: max(1, int(limit))]
    ]
    return {"ok": True, "query": str(text), "hits": hits, "authority": AUTHORITY_LABEL}


def get(document_id: str, tenant_id: str = "local") -> Optional[Dict[str, Any]]:
    document = _DOCUMENTS.get(str(document_id))
    if document is None or document.get("tenant_id") != str(tenant_id):
        return None
    return dict(document)
