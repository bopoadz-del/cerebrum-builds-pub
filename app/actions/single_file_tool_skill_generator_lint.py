"""single_file_tool_skill_generator_lint — generate and lint a single-file tool.

Two ways in: a caller-supplied HTML document is linted as it stands, or the
reference ToolSpec is rendered with the caller's tool name and storage key.
The skill contract itself is a file on disk; its gates are counted, not
restated here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from app.actions._support import accept, refuse, requested
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "single_file_tool_skill_generator_lint"
ENTITY = CAPABILITY_ID
BLOCK_IDS: list[str] = []

ROOT = Path(__file__).resolve().parents[2]


def _versioned(key: str) -> str:
    """A storage key the generator accepts: one versioned localStorage key."""
    import re

    key = re.sub(r"[^a-z0-9._-]+", "-", key.strip().lower()).strip("-") or "tool"
    return key if re.search(r"[._-]v\d+$", key) else key + ".v1"
SKILL_DOC = ROOT / "app" / "factory" / "standards" / "skills" / "single_file_tool.md"
SPEC_PATH = ROOT / "examples" / "executive_programs.tool.json"


def _default_tool(tool_name: str, storage_key: str):
    from app.factory.build.single_file_tool import (
        TabSpec,
        Tokens,
        ToolSpec,
        lint_single_file_tool,
        render_single_file_tool,
    )

    spec = ToolSpec(
        name=tool_name,
        tabs=[TabSpec(id="notes", label="Notes", view="<ul id='notes-list'></ul>")],
        storage_key=storage_key,
        fonts=("Inter", "400", "700"),
        tokens=Tokens(light={"bg": "#ffffff", "fg": "#111111"},
                      dark={"bg": "#111111", "fg": "#f5f5f5"}),
        features={"copy", "export", "restore", "two_tap_clear"},
    )
    html = render_single_file_tool(spec, {"notes": []})
    return html, lint_single_file_tool(html)


def _reference_tool(tool_name: str, storage_key: str):
    from app.factory.build.single_file_tool import (
        lint_single_file_tool,
        load_data,
        load_spec,
        render_single_file_tool,
    )

    spec = load_spec(SPEC_PATH)
    spec = type(spec)(
        name=tool_name,
        tabs=spec.tabs,
        storage_key=storage_key,
        fonts=spec.fonts,
        tokens=spec.tokens,
        features=spec.features,
    )
    data_dir = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
    document = render_single_file_tool(spec, load_data(data_dir))
    return document, lint_single_file_tool(document)


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    try:
        from app.factory.build.single_file_tool import lint_single_file_tool
    except Exception as exc:  # noqa: BLE001
        return refuse(CAPABILITY_ID, f"generator unavailable: {exc}")

    html = payload.get("html")
    if isinstance(html, str) and html.strip():
        findings = lint_single_file_tool(html)
        result: Dict[str, Any] = dict(requested(payload))
        result.update({
            "source": "caller",
            "bytes": len(html),
            "findings": [getattr(f, "rule", str(f)) for f in findings],
            "clean": not findings,
        })
        return accept(CAPABILITY_ID, result)

    tool_name = str(payload.get("tool_name") or "program-notes")
    storage_key = _versioned(str(payload.get("storage_key") or "program-notes.v1"))
    try:
        generated, findings = _reference_tool(tool_name, storage_key)
    except Exception:  # noqa: BLE001 -- fall back to the minimal contract tool
        try:
            generated, findings = _default_tool(tool_name, storage_key)
        except Exception as exc:  # noqa: BLE001
            return refuse(CAPABILITY_ID, f"render refused: {exc}")

    contract = SKILL_DOC.read_text(encoding="utf-8") if SKILL_DOC.is_file() else ""
    result = dict(requested(payload))
    result.update({
        "source": "generator",
        "tool": tool_name,
        "storage_key": storage_key,
        "bytes": len(generated),
        "findings": [getattr(f, "rule", str(f)) for f in findings],
        "clean": not findings,
        "skill_doc": str(SKILL_DOC.relative_to(ROOT)) if contract else None,
        "skill_contract_chars": len(contract),
    })
    return accept(CAPABILITY_ID, result)
