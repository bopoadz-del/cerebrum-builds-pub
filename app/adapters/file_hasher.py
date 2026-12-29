"""The file_hasher block: the sha256 kept with each stored file."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run

from . import storage as storage_adapter


def sha256_of_stored(team_id: Any, storage_file_id: str) -> dict[str, Any]:
    rel = storage_adapter.relative_path(team_id, storage_file_id)
    try:
        result = run("file_hasher", input={"action": "hash"}, action="hash", file_path=rel, algorithms=["sha256"])
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(result, dict) or result.get("status") == "error":
        return {"ok": False, "error": (result or {}).get("error", "hashing failed")}
    digest = (result.get("hashes") or {}).get("sha256") or result.get("sha256")
    if not digest:
        return {"ok": False, "error": "hashing returned no sha256"}
    return {"ok": True, "sha256": digest}
