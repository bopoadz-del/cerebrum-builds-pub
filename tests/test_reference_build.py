"""Reference build parity: regenerate the single-file tool and compare.

The build is deterministic: spec + packs in, one HTML file out. The shipped
reference must be reproducible byte-for-byte, lint clean, and carry the same
week-1 Thursday material the kernel assembles for each track.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from app.action_support import ROOT, load_packs, markdown_export
from app.cerebrum_product_kernel.programs import session_prompt, sessions
from app.factory.build import single_file_tool as tool

SPEC_PATH = ROOT / "app" / "factory" / "examples" / "executive_programs.tool.json"
REFERENCE = ROOT / "factory_outputs" / "executive-programs" / "index.html"


def _spec() -> tool.ToolSpec:
    return tool.load_spec(SPEC_PATH)


def _render() -> str:
    return tool.render_single_file_tool(_spec(), tool.data_from_tracks(load_packs()))


def test_regeneration_matches_the_reference_file():
    assert REFERENCE.is_file(), "the reference tool must be generated"
    assert _render() == REFERENCE.read_text(encoding="utf-8")


def test_both_the_regenerated_file_and_the_reference_lint_clean():
    regenerated = _render()
    assert tool.lint_single_file_tool(regenerated) == []
    assert tool.lint_single_file_tool(REFERENCE.read_text(encoding="utf-8")) == []


def test_reference_carries_the_same_tabs_as_the_spec():
    spec = _spec()
    html = REFERENCE.read_text(encoding="utf-8")
    for tab in spec.tabs:
        assert f'id="tab-{tab.id}"' in html or f'"{tab.id}"' in html
    assert html.count("role=\"tablist\"") == 1


def test_week_one_thursday_prompt_for_each_track_is_the_kernel_prompt():
    start = date(2026, 1, 5)  # a Monday: Thursday is offset 3? no -- offset 3 is not a session
    # Anchor on a Thursday start so week 1 day 0 IS Thursday, as the reference does.
    thursday = date(2026, 11, 5)
    for track in load_packs():
        week_one = [s for s in sessions(thursday, 1) if s.week == 1]
        thursday_session = week_one[0]
        assert thursday_session.date == thursday
        prompt = session_prompt(track, 1, thursday_session)
        assert track.terms[0].weeks[0].theme in prompt
        assert track.terms[0].weeks[0].case.title in prompt


def test_markdown_export_for_an_empty_state_is_deterministic():
    start = date(2026, 1, 5)
    for track in load_packs():
        first = markdown_export(track, start)
        second = markdown_export(track, start)
        assert first == second
        assert track.name in first
        assert "## Week 16" in first


def test_data_block_is_json_and_carries_every_program():
    html = REFERENCE.read_text(encoding="utf-8")
    start = html.index("const DATA = ") + len("const DATA = ")
    end = html.index("};", start) + 1
    data = json.loads(html[start:end])
    ids = {program["id"] for program in data["programs"]}
    assert ids == {track.id for track in load_packs()}
    assert len(data["sessions"]) == sum(track.length_weeks for track in load_packs()) * 6
