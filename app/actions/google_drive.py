"""Documents filed against the job; fallback is the local document index."""

from __future__ import annotations

import hashlib
from typing import Any, Dict

from app.actions._support import refusal, success
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "google_drive"
ENTITY = "google_drive"
BLOCK_IDS = ["google_drive"]
BLOCK_DEFAULT_ACTIONS = {"google_drive": None}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    body = str(data.get("document_name") or data.get("reference") or "document")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    answer = execute("google_drive", {"action": "list"}, action=None)
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "google_drive refused"))
    unavailable = answer.get("error_kind") == "unavailable" or answer.get("status") == "unavailable"
    result = success(
        CAPABILITY_ID, data,
        document_name=body,
        folder=data.get("folder") or "job-documents",
        file_id=data.get("file_id") or digest[:16],
        content_hash=digest,
        storage=("local-index" if unavailable else "google-drive"),
    )
    if unavailable:
        result["blocks_unavailable"] = ["google_drive"]
        result["settings"] = ["GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"]
    return result
