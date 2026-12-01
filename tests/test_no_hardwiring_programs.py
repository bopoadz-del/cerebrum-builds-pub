"""No hardwiring: no string from a domain pack may appear in engine source.

The Program Kernel must be content-free. Every title, author, theme, case
title, decision question, deliverable and criterion in the packs is a needle;
a hit in the kernel, the build tree, the action layer or the vendored reference
kernel means content leaked into code.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
import json

import yaml

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"

#: Trees that must never carry pack content. Absent trees are skipped.
SCAN_ROOTS = (
    ROOT / "app" / "cerebrum_product_kernel" / "programs",
    ROOT / "app" / "factory" / "build",
    ROOT / "app" / "actions",
    ROOT / "vendor" / "blocks" / "program_engine",
    ROOT / "vendor" / "cerebrum" / "blocks" / "program_engine",
)

#: Never scan the packs themselves, nor the tests.
SKIP_PARTS = {"domain_packs", "tests", "__pycache__", ".git"}


def _strings(node) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _strings(item)


#: Document scalars that are engine vocabulary rather than track content: the
#: field the schema fixes to a constant, plus the identifier. Read from the
#: schema document so the test never types a field name.
def _engine_fields() -> set[str]:
    schema = json.loads(
        (ROOT / "app" / "cerebrum_product_kernel" / "programs"
         / "track.v1.schema.json").read_text(encoding="utf-8")
    )
    fixed = {
        name for name, rule in (schema.get("properties") or {}).items()
        if isinstance(rule, dict) and "const" in rule
    }
    return fixed | {"id"}


_NOT_CONTENT = _engine_fields()


def _content_needles() -> list[str]:
    needles: set[str] = set()
    for path in sorted(PACK_DIR.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        for key, value in doc.items():
            if key in _NOT_CONTENT:
                continue
            for text in _strings(value):
                text = text.strip()
                if len(text) >= 4:
                    needles.add(text)
    return sorted(needles)


def _scanned_files() -> list[Path]:
    files: list[Path] = []
    for root in SCAN_ROOTS:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if SKIP_PARTS & set(path.parts):
                continue
            files.append(path)
    return files


NEEDLES = _content_needles()
FILES = _scanned_files()


def _hits(text: str) -> list[str]:
    """Every pack string that appears in ``text``."""
    return [needle for needle in NEEDLES if needle in text]


def test_the_packs_actually_supply_needles() -> None:
    assert NEEDLES, "no content strings found in the domain packs"
    assert len(NEEDLES) >= 100, f"only {len(NEEDLES)} needles collected"


def test_the_scanner_detects_a_planted_leak() -> None:
    """A canary: the scanner must report a leak it is handed."""
    planted = f"some prose {NEEDLES[0]} and more prose"
    assert NEEDLES[0] in _hits(planted)
    assert _hits("nothing to see here") == []


def test_the_kernel_is_in_the_scan() -> None:
    kernel = [p for p in FILES if "cerebrum_product_kernel" in p.parts]
    assert kernel, "the Program Kernel source is not being scanned"


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_pack_content_appears_in_source(path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    hits = _hits(text)
    assert not hits, f"{path.relative_to(ROOT)} hardwires track content: {hits[:5]}"
