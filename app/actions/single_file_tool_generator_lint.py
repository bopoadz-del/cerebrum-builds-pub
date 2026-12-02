"""single_file_tool_generator_lint: generate the phone tool and lint it.

The generator refuses content hardwired into view code; the lint gate returns
one finding per failing contract line. This capability renders the product's
reference file from the checked-in spec and the installed packs, then lints it.
"""

from __future__ import annotations

from typing import Any

from app.action_support import ROOT, load_packs

CAPABILITY_ID = "single_file_tool_generator_lint"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# SKILL READS: app/factory/examples/executive_programs.tool.json,
#              app/factory/build/single_file_tool.py, the domain packs.
# WRITES: the caller's result. NEVER: track text inside view/engine code.

SPEC_PATH = ROOT / "app" / "factory" / "examples" / "executive_programs.tool.json"


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    try:
        from app.factory.build import single_file_tool as tool
    except Exception as exc:  # noqa: BLE001 - a missing generator is a real failure
        return {"ok": False, "error": f"single-file tool generator unavailable: {exc}"}
    spec = tool.ToolSpec.from_json(SPEC_PATH.read_text(encoding="utf-8")) if hasattr(tool.ToolSpec, "from_json") else tool.load_spec(SPEC_PATH)
    tracks = load_packs()
    data = tool.data_from_tracks(tracks)
    html = tool.render_single_file_tool(spec, data)
    findings = tool.lint_single_file_tool(html)
    return {
        "ok": True,
        "result": {
            "spec": spec.name,
            "storage_key": getattr(spec, "storage_key", None) or f"{spec.app_key}.v1",
            "tabs": [tab.id for tab in spec.tabs],
            "programs": [track.id for track in tracks],
            "bytes": len(html),
            "findings": [str(finding) for finding in findings],
            "green": not findings,
        },
    }
