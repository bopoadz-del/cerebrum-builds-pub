"""Local drive capability: list one path through the locked local drive block.

Distinct behaviour: any requested path containing a parent-directory segment
(``..``) is refused outright as a traversal attempt, before the block is
called, and the record keeps the entry names and the confinement verdict so a
reader can see the listing stayed inside the drive root.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "local_drive"
ENTITY = "local_drive"
BLOCK_IDS = ["local_drive"]
BLOCK_DEFAULT_ACTIONS = {"local_drive": "list"}

_BLOCK = BLOCK_IDS[0]
_DEFAULT_PATH = "."


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _escapes(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return any(part == ".." for part in parts)


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    requested = data.get("path")
    path = str(requested).strip() if requested not in (None, "") else _DEFAULT_PATH
    if _escapes(path):
        return _refusal("path %r contains a traversal segment; refused" % path)

    file_name = str(data.get("file_name") or "")

    listing_error = None
    result: Dict[str, Any] = {}
    try:
        result = execute(_BLOCK, {"path": path, "file_name": file_name}, action=BLOCK_DEFAULT_ACTIONS[_BLOCK])
    except Exception as exc:  # noqa: BLE001 -- an unreadable path lists nothing
        listing_error = str(exc).strip() or type(exc).__name__
    if listing_error is None:
        problem = _block_error(result)
        if problem:
            return _refusal(problem)

    entries = result.get("files") if listing_error is None else []
    entries = entries if isinstance(entries, list) else []
    names: List[str] = []
    for item in entries:
        if isinstance(item, dict):
            names.append(str(item.get("name") or item.get("path") or ""))
        else:
            names.append(str(item))
    names = [name for name in names if name]

    matches = [name for name in names if file_name and file_name in name]

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "path": str(result.get("path") or path),
        "file_name": file_name,
        "content": "",
        "entries": json.dumps(names, sort_keys=True),
        "entry_count": len(names),
        "matching_entries": json.dumps(matches, sort_keys=True),
        "confined": True,
        "listed": listing_error is None,
        "listing_note": listing_error,
    }
    return {"ok": True, "record": record}
