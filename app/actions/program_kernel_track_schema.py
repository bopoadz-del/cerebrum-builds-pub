"""program_kernel_track_schema: the track.v1 schema and what the packs load to.

Structure only: the schema document and each installed pack's validated shape.
No track content is returned as a literal -- it is read from the packs.
"""

from __future__ import annotations

from typing import Any

from app.action_support import load_packs, pack_for, pack_summary, schema_document

CAPABILITY_ID = "program_kernel_track_schema"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# SCHEMA READS: app/cerebrum_product_kernel/programs/track.v1.schema.json,
#               app/factory/standards/domain_packs/executive_programs/*.yaml
# WRITES: the caller's result only. NEVER: a hardwired track document.


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    tracks = load_packs()
    selected = pack_for(str(body.get("track_id") or ""), tracks)
    return {
        "ok": True,
        "result": {
            "schema_version": "track.v1",
            "schema": schema_document(),
            "track": pack_summary(selected),
            "installed": [pack_summary(track) for track in tracks if track.id != selected.id],
        },
    }
