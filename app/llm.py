"""Deterministic, grounded answer composition.

This product has no external model provider configured and does not pretend
to one: answers are extractive -- the matching lines from the indexed
customer documents, each with its source document id and line reference, and
an explicit refusal when nothing has been uploaded or nothing matches.
"""

from __future__ import annotations

from typing import Dict, Iterable, List

from app.authority import label_for


def answer(question: str, hits: Iterable[Dict[str, object]]) -> Dict[str, object]:
    sources = list(hits or [])
    if not sources:
        return {
            "answer": None,
            "reason": "no uploaded document answers this question yet",
            "sources": [],
            "authority": label_for("documents"),
        }
    lines: List[str] = []
    cited: List[Dict[str, object]] = []
    for hit in sources:
        text = str(hit.get("text") or "").strip()
        if text and text not in lines:
            lines.append(text)
        cited.append({
            "document_id": hit.get("document_id"),
            "record_id": hit.get("record_id"),
            "filename": hit.get("filename"),
            "line_start": hit.get("line_start"),
            "line_end": hit.get("line_end"),
        })
    return {
        "answer": "\n".join(lines),
        "sources": cited,
        "authority": label_for("documents"),
    }
