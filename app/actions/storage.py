"""storage — store and list files through the Store storage block."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import accept, refuse
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "storage"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["storage"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    filename = str(payload.get("filename") or "program-note.txt")
    content = str(payload.get("content") or "program record")
    answer = execute("storage", {"content": content, "filename": filename},
                     action="store")
    if answer.get("status") == "error" or answer.get("error"):
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="storage")
    file_id = answer.get("file_id")
    listing = execute("storage", {}, action="list")
    return accept(CAPABILITY_ID, {
        "file_id": file_id,
        "filename": filename,
        "files": listing.get("files", []),
        "count": listing.get("count", 0),
    })
