"""Grounded retrieval over uploaded documents.

A document is {text, source, page}.  Answers are extracted verbatim from a
matching passage and always carry the source document and page; when no
passage matches, the surface refuses instead of inventing an answer.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "of", "to", "in", "on",
    "for", "and", "or", "what", "which", "who", "how", "does", "do", "did",
    "with", "at", "by", "from", "that", "this", "it", "be", "as", "per",
})


def _terms(text: str) -> List[str]:
    return [w for w in _WORD.findall(str(text).lower()) if w not in STOP]


def _sentences(text: str) -> List[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?;])\s+|\n+", str(text)) if part.strip()]


def _documents(raw: Any) -> List[Dict[str, Any]]:
    docs: List[Dict[str, Any]] = []
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if isinstance(item, dict) and item.get("text"):
                docs.append({
                    "text": str(item.get("text")),
                    "source": str(item.get("source") or item.get("document") or "document"),
                    "page": int(item.get("page") or 1),
                })
    return docs


def answer(question: str, documents: Any) -> Dict[str, Any]:
    """Answer from the documents or refuse; never invent a citation."""
    docs = _documents(documents)
    wanted = set(_terms(question))
    if not docs:
        return {"ok": False, "refused": True,
                "reason": "no documents have been uploaded",
                "answer": None, "source_document": None, "source_page": None}
    best: Tuple[float, Dict[str, Any], str] = (0.0, {}, "")
    for doc in docs:
        for sentence in _sentences(doc["text"]):
            words = set(_terms(sentence))
            if not words or not wanted:
                continue
            score = len(words & wanted) / float(len(wanted))
            if score > best[0]:
                best = (score, doc, sentence)
    if best[0] < 0.34:
        return {"ok": False, "refused": True,
                "reason": "the answer is not in the uploaded documents",
                "answer": None, "source_document": None, "source_page": None}
    doc = best[1]
    return {"ok": True, "refused": False, "answer": best[2],
            "source_document": doc["source"], "source_page": doc["page"],
            "score": round(best[0], 4)}


def ingest(text: str, source: str, page: int = 1) -> Dict[str, Any]:
    """Content-addressed ingestion record (immutable)."""
    import hashlib

    digest = hashlib.sha256(str(text).encode("utf-8")).hexdigest()
    return {"document_id": digest, "text": str(text), "source": str(source),
            "page": int(page)}
