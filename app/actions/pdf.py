"""pdf — extract a document's text through the Store pdf block.

A supplied document is handed to the Store pdf block (the block owns the
engine choice: pdfplumber, pypdf or PyMuPDF). Only when that block reports it
has no parser for this image does the handler fall back to its own pypdf read,
and the answer says which engine served it. With no document there is nothing
to extract: the answer is ``awaiting_document``, never an invented page.
"""

from __future__ import annotations

import os
from typing import Any, Dict

from app.actions._support import (
    accept,
    digest,
    file_digest,
    requested,
    request_digest,
)
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "pdf"
ENTITY = CAPABILITY_ID
#: The pdf block is invoked per document, not per request: its own contract
#: refuses an absent file, so it is not declared as an unconditional
#: dependency. See KNOWN_INCOMPLETE.md.
BLOCK_IDS: list[str] = []


def _local_extract(path: str) -> Dict[str, Any]:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # noqa: BLE001 -- no parser in this image
        return {"engine": "unavailable", "pages": 0, "text": "",
                "error": f"{type(exc).__name__}: {exc}"}
    try:
        reader = PdfReader(path)
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 -- a bad file is data, not a crash
        return {"engine": "failed", "pages": 0, "text": "",
                "error": f"{type(exc).__name__}: {exc}"}
    return {"engine": "pypdf", "pages": len(pages), "text": "\n".join(pages)}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    path = str(payload.get("file_path") or "")
    operation = str(payload.get("operation") or "extract_text")
    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "operation": operation,
        "path_digest": digest(path),
        "document_present": bool(path) and os.path.isfile(path),
    })

    if not result["document_present"]:
        result.update({"text": "", "pages": 0, "engine": "awaiting_document",
                       "block": None})
        return accept(CAPABILITY_ID, result)

    result["file_digest"] = file_digest(path)
    result["bytes"] = os.path.getsize(path)
    answer = execute("pdf", {"file_path": path, "operation": operation},
                     params={"operation": operation})
    if answer.get("status") != "error":
        text = str(answer.get("text") or "")
        result.update({
            "text": text,
            "text_digest": digest(text),
            "pages": answer.get("pages", 0),
            "engine": answer.get("engine") or "store_pdf",
            "block": "pdf",
        })
        return accept(CAPABILITY_ID, result)

    # The block was reached and refused (typically: no rasteriser in this
    # image). Fall back to the local text-layer reader and report both.
    local = _local_extract(path)
    result.update({
        "text": local["text"],
        "text_digest": digest(local["text"]),
        "pages": local["pages"],
        "engine": local["engine"],
        "block": "pdf",
        "block_refusal": str(answer.get("error")),
    })
    if local["engine"] in ("unavailable", "failed"):
        result["note"] = "no PDF parser is installed in this image"
    return accept(CAPABILITY_ID, result)
