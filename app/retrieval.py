"""Retrieval for Stock List.

The brief declares no documents, no uploads and no outside sources, so this
platform ships no corpus and no ingest surface. Retrieval is not configured:
a caller that asks for documents is told so, and nothing is fabricated in
their place.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


class RetrievalNotConfigured(RuntimeError):
    """This product has no document corpus."""


def available() -> bool:
    return False


def query(text: str, **kwargs: Any) -> List[Dict[str, Any]]:
    raise RetrievalNotConfigured(
        "Stock List declares no documents; %s cannot be retrieved" % repr(text)[:80]
    )


def status() -> Dict[str, Any]:
    return {
        "configured": False,
        "reason": "the brief declares documents.file_types=[] and uploads=false",
        "documents": 0,
    }
