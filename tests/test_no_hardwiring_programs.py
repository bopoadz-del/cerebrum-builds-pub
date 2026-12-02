"""No hardwiring: every content string in both packs is absent from the code.

The needles are read from the packs at test time; the scan covers the kernel,
the factory skill/tooling and the capability code. A hit names file and string.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.action_support import ROOT, load_packs

SCAN_ROOTS = (
    ROOT / "app" / "cerebrum_product_kernel",
    ROOT / "app" / "factory",
    ROOT / "app" / "actions",
    ROOT / "app" / "action_support.py",
    ROOT / "app" / "action_support.py".replace("action_support.py", "formulas.py"),
)
EXCLUDED_PARTS = ("domain_packs", "tests", "examples", "factory_outputs", "__pycache__")
MIN_LENGTH = 12


def _content_strings() -> list[str]:
    found: set[str] = set()
    for track in load_packs():
        found.add(track.name)
        for term in track.terms:
            found.add(term.name)
            found.add(term.outcome)
            for week in term.weeks:
                found.add(week.theme)
                found.add(week.case.title)
                found.add(week.case.decision_question)
                found.add(week.deliverable.title)
                found.add(week.deliverable.brief)
                for reading in week.readings:
                    found.add(reading.title)
                    found.add(reading.author)
        for criterion in track.rubric.criteria:
            found.add(criterion.name)
    return sorted(text for text in found if len(text) >= MIN_LENGTH)


def _sources() -> list[Path]:
    paths: list[Path] = []
    for root in SCAN_ROOTS:
        if root.is_file():
            paths.append(root)
            continue
        for path in root.rglob("*.py"):
            if any(part in EXCLUDED_PARTS for part in path.relative_to(ROOT).parts):
                continue
            paths.append(path)
    return sorted(paths)


def test_no_pack_content_string_appears_in_kernel_or_factory_code():
    needles = _content_strings()
    assert needles, "the packs must contain content to prove"
    hits = []
    for path in _sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        for needle in needles:
            if needle in text:
                hits.append((str(path.relative_to(ROOT)), needle))
    assert hits == [], "hardwired pack content: %r" % (hits[:5],)


def test_the_proof_capability_reports_zero_hits():
    from app.actions import proof_no_hardwiring

    out = proof_no_hardwiring.handle({"scope": "all", "title": "proof"})
    assert out["ok"] is True
    assert out["result"]["clean"] is True, out["result"]["hits"][:5]
    assert out["result"]["files_scanned"] > 0
