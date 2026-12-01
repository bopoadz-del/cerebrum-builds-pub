"""skills — list and read the Factory skill library through the Store block."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import accept, digest, refuse, requested, request_digest
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "skills"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["skills"]


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    action = str(payload.get("action") or "list")
    if action not in ("hints", "validation", "style", "workflow", "list", "full"):
        action = "list"
    answer = execute("skills", {"deliverable": str(payload.get("deliverable") or "")},
                     action=action)
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="skills")
    deliverable = str(payload.get("deliverable") or "")
    library = answer.get("deliverables", []) or []
    needle = deliverable.strip().lower()
    matches = [
        row for row in library
        if needle and any(
            isinstance(value, str) and needle in value.lower()
            for value in row.values()
        )
    ] if library and needle else []
    result = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "action": action,
        "deliverable": deliverable,
        "deliverable_digest": digest(deliverable),
        "library_size": len(library) if isinstance(library, list) else 0,
        "matches": matches,
        "match_count": len(matches),
        "deliverables": library,
        "detail": answer,
    })
    return accept(CAPABILITY_ID, result)
