"""Deterministic, offline retrieval over ingested contract sources.

No corpus is seeded. A document is content-addressed by the hash of its raw
bytes and its clauses keep their clause reference, so every answer can be
traced back to the source that produced it.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Iterable, List, Optional

_WORD = re.compile(r"[A-Za-z0-9]+")
_CLAUSE_HEADING = re.compile(
    r"^\s*(?:clause\s+)?(\d+(?:\.\d+)*|[A-Z]{1,3}[-.]?\d+)\s*[.):-]?\s+(.*)$",
    re.IGNORECASE,
)


def content_hash(raw: Any) -> str:
    if isinstance(raw, bytes):
        payload = raw
    else:
        payload = str(raw or "").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def tokens(text: Any) -> List[str]:
    return [word.lower() for word in _WORD.findall(str(text or ""))]


def split_clauses(text: Any) -> List[Dict[str, str]]:
    """Split document text into clauses with a stable reference each."""
    clauses: List[Dict[str, str]] = []
    current_ref = "1"
    current: List[str] = []

    def flush() -> None:
        body = " ".join(part.strip() for part in current if part.strip()).strip()
        if body:
            clauses.append({"clause_reference": current_ref, "clause_text": body})

    for line in str(text or "").splitlines():
        match = _CLAUSE_HEADING.match(line)
        if match:
            flush()
            current_ref = match.group(1)
            current = [match.group(2)]
        else:
            current.append(line)
    flush()
    if not clauses and str(text or "").strip():
        clauses.append({"clause_reference": "1", "clause_text": str(text).strip()})
    return clauses


def search(query: Any, clauses: Iterable[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    wanted = set(tokens(query))
    scored: List[Dict[str, Any]] = []
    for clause in clauses or []:
        text = str(clause.get("clause_text") or "")
        overlap = len(wanted & set(tokens(text)))
        if overlap or not wanted:
            scored.append({**clause, "score": overlap})
    scored.sort(key=lambda row: (-int(row.get("score") or 0), str(row.get("clause_reference") or "")))
    return scored[: max(int(limit or 0), 1)]


def excerpt(text: Any, limit: int = 240) -> str:
    body = " ".join(str(text or "").split())
    return body[:limit]
