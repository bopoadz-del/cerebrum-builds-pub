"""Retrieval surface.

This product has no ingested contract documents yet: the configuration
settings stand in their place.  The surface exists and answers honestly with
an empty, labelled result rather than inventing a corpus.
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.authority import DOCUMENTS, label


def search(query: str, tenant_id: str, limit: int = 10) -> Dict[str, Any]:
    return {
        "ok": True,
        "query": str(query or ""),
        "items": [],
        "total": 0,
        "note": "no contract documents have been ingested; commercial figures come from contract settings",
        **label(DOCUMENTS),
    }


def ingest(document: str, tenant_id: str, source: str = "") -> Dict[str, Any]:
    return {
        "ok": False,
        "error": "document ingestion is not enabled for this prototype; no contract documents exist yet",
        **label(DOCUMENTS),
    }
