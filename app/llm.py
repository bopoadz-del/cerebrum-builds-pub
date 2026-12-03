"""Offline answer composition from cited sources.

No network call and no model call: an answer is built from the clauses the
retrieval layer returned, and it carries the clause reference and authority
label of each source it used. When nothing is retrieved the answer says so
instead of inventing one.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

from app import retrieval


def answer_from_sources(question: Any, clauses: Iterable[Dict[str, Any]], limit: int = 3) -> Dict[str, Any]:
    hits = retrieval.search(question, clauses, limit=limit)
    if not hits:
        return {
            "answer": "No ingested contract source covers this question.",
            "citations": [],
            "authority_label": "layer 2: documents",
            "grounded": False,
        }
    citations = [
        {
            "clause_reference": hit.get("clause_reference"),
            "source_document_id": hit.get("source_document_id") or hit.get("document_id"),
            "authority_label": hit.get("authority_label") or "layer 2: documents",
        }
        for hit in hits
    ]
    answer = " ".join(
        "%s: %s" % (hit.get("clause_reference"), retrieval.excerpt(hit.get("clause_text"), 320))
        for hit in hits
    )
    return {
        "answer": answer,
        "citations": citations,
        "authority_label": "layer 2: documents",
        "grounded": True,
    }
