"""The storage block: keeps each original under DATA_DIR, per site team, with an id of its own."""

from __future__ import annotations

import base64
from typing import Any

from factory_stamped.store_blocks import run


def _folder(team_id: Any) -> str:
    return f"team_{team_id}"


def store_bytes(team_id: Any, filename: str, raw: bytes) -> dict[str, Any]:
    payload = {
        "action": "store",
        "content": base64.b64encode(raw).decode("ascii"),
        "encoding": "base64",
        "filename": filename,
    }
    try:
        result = run("storage", input=payload, data_dir=_folder(team_id))
    except Exception as exc:
        return {"stored": False, "error": str(exc)}
    if not isinstance(result, dict) or not result.get("stored"):
        return {"stored": False, "error": (result or {}).get("error", "storage did not store the file")}
    return result


def retrieve_bytes(team_id: Any, file_id: str) -> dict[str, Any]:
    payload = {"action": "retrieve", "file_id": file_id}
    try:
        result = run("storage", input=payload, data_dir=_folder(team_id))
    except Exception as exc:
        return {"found": False, "error": str(exc)}
    if not isinstance(result, dict) or result.get("error") or "content" not in result:
        return {"found": False, "error": (result or {}).get("error", "file not found")}
    content = result.get("content") or ""
    if result.get("encoding") == "base64":
        raw = base64.b64decode(content)
    else:
        raw = content.encode("utf-8")
    return {"found": True, "raw": raw, "filename": result.get("filename"), "size": result.get("size")}


def relative_path(team_id: Any, file_id: str) -> str:
    """Path under DATA_DIR (the block's files root), for file_hasher."""
    return f"storage/{_folder(team_id)}/{file_id}"
