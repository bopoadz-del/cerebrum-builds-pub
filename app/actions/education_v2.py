"""education_v2 — analyse education document text through the Store block."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import accept, refuse, requested
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "education_v2"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["education_v2"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    text = str(payload.get("text") or payload.get("title") or "")
    params = {}
    if payload.get("document_type"):
        params["document_type"] = str(payload["document_type"])
    answer = execute("education_v2", {"text": text}, params=params)
    if answer.get("status") == "error" or answer.get("error"):
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="education_v2")
    result = dict(requested(payload))
    result.update({
        "document_type": answer.get("document_type"),
        "entities": answer.get("entities"),
        "compliance": answer.get("compliance"),
        "text_length": len(text),
    })
    return accept(CAPABILITY_ID, result)
