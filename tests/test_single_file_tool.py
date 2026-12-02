"""Tests for the single-file tool generator and its lint gate.

No network, no server: every assertion is against pure Python output.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "factory" / "build" / "single_file_tool.py"
SPEC_PATH = ROOT / "app" / "factory" / "examples" / "executive_programs.tool.json"
REFERENCE = ROOT / "factory_outputs" / "executive-programs" / "index.html"


def _load_module():
    try:  # normal package import when the checkout is importable
        from app.factory.build import single_file_tool as module

        return module
    except Exception:  # pragma: no cover - namespace/package variance
        spec = importlib.util.spec_from_file_location("single_file_tool_under_test", MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module


sft = _load_module()


def _spec(**overrides):
    payload = {
        "name": "Executive Programs",
        "app_key": "executive-programs",
        "fonts": ["Inter", "400;600", "family=Inter:wght@400;600"],
        "tokens": {
            "light": {"bg": "#f6f5f2", "surface": "#ffffff", "text": "#14161a", "line": "#d8d6d0", "accent": "#1f6feb"},
            "dark": {"bg": "#0f1115", "surface": "#171a20", "text": "#e8eaee", "line": "#2a2f38", "accent": "#6ea8fe"},
        },
        "features": ["copy", "dictation", "export", "restore", "two_tap_clear"],
        "tabs": [
            {"id": "programs", "label": "Programs", "kind": "grid"},
            {"id": "sessions", "label": "Sessions", "kind": "prompt"},
            {"id": "gradebook", "label": "Gradebook", "kind": "grade"},
            {"id": "export", "label": "Export", "kind": "export"},
        ],
    }
    payload.update(overrides)
    return sft.ToolSpec.from_dict(payload)


def _track(length_weeks=16, track_id="coo-v1", name="Chief Operating Officer Program"):
    terms = []
    week = 1
    term_number = 1
    while week <= length_weeks:
        weeks = []
        for offset in range(4):
            if week > length_weeks:
                break
            weeks.append(
                {
                    "number": week,
                    "theme": f"Operating cadence for block {week}",
                    "readings": [
                        {"title": f"Reading {week}", "author": "A. Author", "chapters": "1-3"},
                    ],
                    "case": {
                        "title": f"Case {week}: margin reset",
                        "decision_question": f"What should the COO do in week {week}?",
                        "public_sources": [f"https://example.org/source-{week}"],
                    },
                    "deliverable": {"title": f"Memo {week}", "brief": f"Two page memo for week {week}.", "pages": 2},
                }
            )
            week += 1
        terms.append(
            {
                "number": term_number,
                "name": f"Term {term_number}",
                "outcome": f"Outcome for term {term_number}",
                "defense_minutes": 45,
                "weeks": weeks,
            }
        )
        term_number += 1
    return {
        "id": track_id,
        "name": name,
        "audience": "Sitting and aspiring COOs",
        "length_weeks": length_weeks,
        "hours_per_week": 9,
        "rubric": {
            "points_each": 20,
            "bands": {"A": 90, "B": 80, "C": 70, "rewrite_below": 70},
            "criteria": [
                {"name": "Problem framing", "full_marks": 20},
                {"name": "Evidence use", "full_marks": 20},
                {"name": "Decision quality", "full_marks": 20},
                {"name": "Execution plan", "full_marks": 20},
                {"name": "Communication", "full_marks": 20},
            ],
        },
        "weights": {"memos": 0.4, "defenses": 0.3, "capstone": 0.3},
        "terms": terms,
    }


def _render():
    data = sft.data_from_tracks([_track()])
    return sft.render_single_file_tool(_spec(), data), data


def test_render_lints_clean_with_one_script():
    html, data = _render()
    assert sft.lint_single_file_tool(html) == []
    assert html.count("<script") == 1
    assert html.count("</script>") == 1
    assert len(data["programs"]) == 1
    assert "<title>Executive Programs</title>" in html


def test_emitted_file_carries_the_features():
    html, _ = _render()
    assert "SpeechRecognition" in html
    assert "webkitSpeechRecognition" in html
    assert "FileReader" in html
    assert 'location.protocol === "file:"' in html
    assert "navigator.clipboard" in html
    assert 'const DATA = {' in html
    assert "Tap again to confirm" in html


def test_content_in_tab_label_is_refused():
    program_name = "Chief Operating Officer Program"
    data = sft.data_from_tracks([_track(name=program_name)])
    spec = _spec(tabs=[{"id": "programs", "label": program_name, "kind": "grid"}])
    with pytest.raises(sft.ToolSpecError) as excinfo:
        sft.render_single_file_tool(spec, data)
    assert program_name in str(excinfo.value)


def test_lint_flags_a_second_script_tag():
    html, _ = _render()
    broken = html.replace("</body>", "<script>var extra = 1;</script>\n</body>")
    findings = sft.lint_single_file_tool(broken)
    assert findings
    assert any("script" in finding.detail for finding in findings)


def test_lint_flags_alert():
    html, _ = _render()
    broken = html.replace("/* INIT */", "alert(1);\n/* INIT */", 1)
    findings = sft.lint_single_file_tool(broken)
    assert findings
    assert any("alert(" in finding.detail for finding in findings)


def test_lint_flags_unguarded_clipboard():
    html, _ = _render()
    broken = html.replace("navigator.clipboard.writeText(String(text)).then(done).catch(function () {", "navigator.clipboard.writeText(String(text)).then(done);\n  if (0) (function () {")
    assert broken != html
    findings = sft.lint_single_file_tool(broken)
    assert any("clipboard" in finding.detail for finding in findings)


def test_reference_file_lints_clean():
    if not REFERENCE.exists():
        pytest.skip(f"reference tool not generated at {REFERENCE}")
    html = REFERENCE.read_text(encoding="utf-8")
    assert sft.lint_single_file_tool(html) == []
    assert html.count("<script") == 1


def test_data_from_tracks_six_sessions_per_week():
    data = sft.data_from_tracks([_track(length_weeks=16)])
    sessions = data["sessions"]
    assert len(sessions) == 96
    assert {session["day_offset"] for session in sessions} == {0, 1, 2, 4, 5, 6}
    assert not [session for session in sessions if session["day_offset"] == 3]
    assert {session["week"] for session in sessions} == set(range(1, 17))
    assert all(len([s for s in sessions if s["week"] == week]) == 6 for week in range(1, 17))
    first_week = [s for s in sessions if s["week"] == 1]
    assert [s["minutes"] for s in first_week] == [90, 60, 120, 90, 90, 60]
    assert len({s["id"] for s in sessions}) == 96


def test_spec_file_matches_the_shipped_tool():
    assert SPEC_PATH.exists()
    spec = sft.load_spec(SPEC_PATH)
    assert spec.store_key == "executive-programs.v1"
    assert [tab.id for tab in spec.tabs] == ["programs", "sessions", "gradebook", "export"]
    assert spec.features == {"copy", "dictation", "export", "restore", "two_tap_clear"}
    html = sft.render_single_file_tool(spec, sft.data_from_tracks([_track(length_weeks=4)]))
    assert sft.lint_single_file_tool(html) == []


def test_unknown_tab_kind_is_refused():
    with pytest.raises(sft.ToolSpecError):
        sft.TabSpec(id="odd", label="Odd", kind="slideshow")
