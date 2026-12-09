"""Chunking and lexical retrieval over customer-supplied documents.

No corpus is seeded: the index is empty until the customer uploads a price
list, service menu or procedures file. Chunks carry their source document id
and line range, so every derived answer traces back to its source.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List

_WORD = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> List[str]:
    return _WORD.findall(str(text or "").lower())


def chunk_text(text: str, max_chars: int = 600) -> List[Dict[str, object]]:
    """Split text on blank lines/paragraphs, then on length; keep line refs."""
    raw = str(text or "").replace("\r\n", "\n")
    paragraphs: List[Dict[str, object]] = []
    line = 1
    for block in re.split(r"\n\s*\n", raw):
        body = block.strip("\n")
        if body.strip():
            start = line
            end = line + body.count("\n")
            paragraphs.append({"text": body, "line_start": start, "line_end": end})
        line += block.count("\n") + 1
    chunks: List[Dict[str, object]] = []
    for para in paragraphs:
        body = str(para["text"])
        if len(body) <= max_chars:
            chunks.append(para)
            continue
        step = max_chars
        for offset in range(0, len(body), step):
            piece = body[offset:offset + step]
            chunks.append({"text": piece, "line_start": para["line_start"], "line_end": para["line_end"]})
    if not chunks and raw.strip():
        chunks.append({"text": raw.strip(), "line_start": 1, "line_end": raw.count("\n") + 1})
    return chunks


def score(query: str, text: str) -> float:
    wanted = set(tokens(query))
    if not wanted:
        return 0.0
    have = tokens(text)
    if not have:
        return 0.0
    hits = sum(1 for word in have if word in wanted)
    coverage = len(wanted & set(have)) / float(len(wanted))
    return hits / float(len(have)) + coverage


def search(query: str, documents: Iterable[Dict[str, object]], limit: int = 5) -> List[Dict[str, object]]:
    ranked: List[Dict[str, object]] = []
    for doc in documents:
        for chunk in doc.get("chunks") or []:
            value = score(query, str(chunk.get("text", "")))
            if value <= 0:
                continue
            ranked.append({
                "document_id": doc.get("document_id"),
                "record_id": doc.get("record_id"),
                "filename": doc.get("filename"),
                "text": chunk.get("text"),
                "line_start": chunk.get("line_start"),
                "line_end": chunk.get("line_end"),
                "score": round(value, 4),
            })
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[:limit]
