"""export_backup_restore: Markdown rendering, JSON backup and restore.

The Markdown layout, backup envelope and restore refusal are the kernel's;
the track content is the installed pack's.
"""

from __future__ import annotations

import json
from typing import Any

from app.action_support import (
    backup_blob,
    load_packs,
    markdown_export,
    pack_for,
    parse_start,
    restore_blob,
)

CAPABILITY_ID = "export_backup_restore"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# EXPORT READS: the domain pack + the kernel export module.
# WRITES: the caller's result. NEVER: a hardwired Markdown body or state.


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    track = pack_for(str(body.get("track_id") or ""), load_packs())
    start = parse_start(body.get("start_date"))
    kind = str(body.get("action_kind") or "export")
    document = markdown_export(track, start)
    blob = backup_blob(track, start)
    result: dict[str, Any] = {
        "track": track.id,
        "action": kind,
        "markdown": document,
        "markdown_chars": len(document),
        "backup": blob,
    }
    if kind == "restore":
        source = str(body.get("state") or "").strip() or blob
        try:
            state = restore_blob(source)
        except Exception as exc:  # RestoreError is the kernel's typed refusal
            return {"ok": False, "error": f"restore refused: {exc}"}
        result["restored"] = json.loads(state.model_dump_json())
    else:
        state = restore_blob(blob)
        result["restored"] = json.loads(state.model_dump_json())
    return {"ok": True, "result": result}
