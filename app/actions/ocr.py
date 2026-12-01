"""ocr — read a document through the Store ocr block.

A supplied document goes to the Store ocr block first; when this image has no
rasteriser the block says so and the handler reports that refusal (and tries
its own reader) instead of inventing a transcription. With no document the
answer is ``awaiting_document``. The text returned is always the text an
engine produced, addressed by its own digest.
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
CAPABILITY_ID = "ocr"
ENTITY = CAPABILITY_ID
#: The ocr block is invoked per document: its own contract refuses an absent
#: file, so it is not an unconditional dependency. See KNOWN_INCOMPLETE.md.
BLOCK_IDS: list[str] = []


def _local_text(path: str) -> Dict[str, Any]:
    try:
        import pytesseract
        from PIL import Image
    except Exception as exc:  # noqa: BLE001 -- no engine in this image
        return {"engine": "unavailable", "pages": 0, "text": "",
                "error": f"{type(exc).__name__}: {exc}"}
    try:
        text = pytesseract.image_to_string(Image.open(path)) or ""
    except Exception as exc:  # noqa: BLE001 -- an engine failure is data
        return {"engine": "failed", "pages": 0, "text": "",
                "error": f"{type(exc).__name__}: {exc}"}
    return {"engine": "tesseract", "pages": 1, "text": text}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    path = str(payload.get("file_path") or "")
    languages = payload.get("languages") or ["en"]
    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "languages": list(languages) if isinstance(languages, (list, tuple))
        else [str(languages)],
        "path_digest": digest(path),
        "document_present": bool(path) and os.path.isfile(path),
    })

    if not result["document_present"]:
        result.update({"text": "", "pages": 0, "engine": "awaiting_document",
                       "block": None})
        return accept(CAPABILITY_ID, result)

    result["file_digest"] = file_digest(path)
    result["bytes"] = os.path.getsize(path)
    answer = execute("ocr", {"file_path": path, "languages": result["languages"]},
                     params={"languages": result["languages"]})
    if answer.get("status") != "error":
        text = str(answer.get("text") or "")
        result.update({
            "text": text,
            "text_digest": digest(text),
            "pages": answer.get("pages", 0),
            "engine": answer.get("engine") or "store_ocr",
            "block": "ocr",
        })
        return accept(CAPABILITY_ID, result)

    local = _local_text(path)
    result.update({
        "text": local["text"],
        "text_digest": digest(local["text"]),
        "pages": local["pages"],
        "engine": local["engine"],
        "block": "ocr",
        "block_refusal": str(answer.get("error")),
    })
    if local["engine"] in ("unavailable", "failed"):
        result["note"] = "no OCR engine is installed in this image"
    return accept(CAPABILITY_ID, result)
