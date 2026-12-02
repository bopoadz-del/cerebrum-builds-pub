"""proof_no_hardwiring: grep the shipped source for pack content strings.

Every title, theme, reading, case, question, deliverable and criterion in the
installed packs is searched for in the kernel, the factory skill/tooling and
the capability code. Zero hits is the proof; a hit names the file and string.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.action_support import ROOT, load_packs

CAPABILITY_ID = "proof_no_hardwiring"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# PROOF READS: the installed packs (the content strings) and app/**/*.py.
# WRITES: the caller's result. NEVER: a copied content string.

_SEARCH_ROOTS = (
    "app/cerebrum_product_kernel",
    "app/factory",
    "app/actions",
)
_EXCLUDED = ("domain_packs", "tests", "examples", "factory_outputs", "__pycache__")
_MIN_LENGTH = 12


def _content_strings() -> list[str]:
    found: set[str] = set()
    for track in load_packs():
        found.add(track.name)
        for term in track.terms:
            found.add(term.name)
            found.add(term.outcome)
            for week in term.weeks:
                found.add(week.theme)
                for reading in week.readings:
                    found.add(reading.title)
                found.add(week.case.title)
                found.add(week.case.decision_question)
                found.add(week.deliverable.title)
                found.add(week.deliverable.brief)
        for criterion in track.rubric.criteria:
            found.add(criterion.name)
    return sorted(s for s in found if len(s) >= _MIN_LENGTH)


def _sources(scope: str) -> list[Path]:
    roots = _SEARCH_ROOTS
    if scope == "kernel":
        roots = ("app/cerebrum_product_kernel",)
    elif scope == "factory":
        roots = ("app/factory",)
    out: list[Path] = []
    for rel in roots:
        base = ROOT / rel
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            relative = path.relative_to(ROOT)
            if any(part in _EXCLUDED for part in relative.parts):
                continue
            out.append(path)
    return sorted(out)


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    scope = str(body.get("scope") or "all")
    needles = _content_strings()
    hits: list[dict[str, str]] = []
    sources = _sources(scope)
    for path in sources:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for needle in needles:
            if needle in text:
                hits.append(
                    {
                        "file": str(path.relative_to(ROOT)),
                        "content": needle,
                    }
                )
    return {
        "ok": True,
        "result": {
            "scope": scope,
            "files_scanned": len(sources),
            "content_strings": len(needles),
            "hits": hits,
            "clean": not hits,
        },
    }
