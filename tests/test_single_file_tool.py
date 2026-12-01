"""Contract tests for the Single-File Tool skill: generator, linter and CLI.

The contract itself lives in
``app/factory/standards/skills/single_file_tool.md``; every test here is one of
its gates made executable.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.factory.build.single_file_tool import (
    FEATURE_ORDER,
    SECTION_ORDER,
    Finding,
    TabSpec,
    Tokens,
    ToolSpec,
    ToolSpecError,
    lint_single_file_tool,
    load_data,
    render_single_file_tool,
    spec_from_dict,
)

ROOT = Path(__file__).resolve().parents[1]

#: Content is data: the renderer injects it, the code never mentions it.
CONTENT = {
    "plan": {"summary": "Two-week plan", "goal": "Ship the tool", "step": "Ask"},
    "notes": {"body": "Draft"},
}

PLAN_VIEW = (
    '<p class="lede" data-bind="plan.summary"></p>\n'
    '<div class="stack">\n'
    '<label for="goal-1">Goal</label>\n'
    '<textarea id="goal-1" data-field="plan.goal" rows="3"></textarea>\n'
    "</div>"
)
NOTES_VIEW = (
    "<table><thead><tr>"
    '<th scope="col">Step</th>'
    "</tr></thead><tbody><tr>"
    '<td data-bind="plan.step"></td>'
    "</tr></tbody></table>"
)


def make_spec(**overrides) -> ToolSpec:
    """A complete, contract-satisfying spec; keyword arguments replace fields."""
    fields = dict(
        name="Session Planner",
        tabs=[
            TabSpec(id="plan", label="Plan", view=PLAN_VIEW),
            TabSpec(id="notes", label="Notes", view=NOTES_VIEW),
        ],
        storage_key="session-planner.v1",
        fonts=("Newsreader", "Inter", "400;600"),
        tokens=Tokens(
            light={"bg": "#fbfaf7", "ink": "#171613"},
            dark={"bg": "#12130f", "ink": "#f4f2ec"},
        ),
        features=set(FEATURE_ORDER),
    )
    fields.update(overrides)
    return ToolSpec(**fields)


@pytest.fixture(scope="module")
def html() -> str:
    return render_single_file_tool(make_spec(), CONTENT)


# ---------------------------------------------------------------------------
# The happy path: a rendered tool passes every gate
# ---------------------------------------------------------------------------


def test_rendered_tool_lints_clean(html):
    findings = lint_single_file_tool(html)
    assert findings == [], [str(finding) for finding in findings]


def test_rendered_tool_is_one_document(html):
    assert html.startswith("<!DOCTYPE html>")
    assert html.count("<script") == 1
    assert html.count("<style") == 1
    assert "{{" not in html and "}}" not in html
    assert "<iframe" not in html
    assert "fetch(" not in html


def test_file_order_is_fixed(html):
    title_at = html.index("<title>")
    sides_at = html.index('name="claude:viewport-fit-sides"')
    font_at = html.index("https://fonts.googleapis.com/css2")
    style_at = html.index("<style>")
    body_at = html.index("<body>")
    script_at = html.index("<script>")
    assert title_at < sides_at < font_at < style_at < body_at < script_at
    assert html.count("https://fonts.googleapis.com") == 1


def test_script_sections_are_ordered(html):
    positions = [html.find("SECTION: " + name + " =====") for name in SECTION_ORDER]
    assert all(position >= 0 for position in positions), positions
    assert positions == sorted(positions), positions
    # The init() call is the last thing the script does.
    assert html.rindex("init();") > positions[-1]


def test_phone_layout_gates(html):
    assert "position: sticky" in html
    assert "env(safe-area-inset-top, 0px)" in html
    assert "body::before" in html
    assert "max(16px, env(safe-area-inset-left, 0px))" in html
    assert "max(16px, env(safe-area-inset-right, 0px))" in html
    assert "max(24px, env(safe-area-inset-bottom, 0px))" in html
    assert "max-width: 760px" in html
    assert "min-width: 0" in html
    assert ".wrap {" in html and "overflow-x: auto" in html


def test_tokens_and_dark_blocks(html):
    assert html.count("color-scheme: dark;") == 2
    assert "@media (prefers-color-scheme: dark)" in html
    assert ':root[data-theme="dark"]' in html
    assert "--bg: #fbfaf7;" in html
    assert "--bg: #12130f;" in html


def test_interaction_gates(html):
    assert 'role="tablist"' in html
    assert 'aria-selected="true"' in html
    assert 'role="tabpanel"' in html
    assert "navigator.clipboard.writeText" in html
    assert ".catch(" in html
    assert 'execCommand("copy")' in html
    assert "Copy as Markdown" in html and "Copy as JSON" in html
    assert "Tap again to confirm" in html
    assert "webkitSpeechRecognition" in html
    assert "continuous = true" in html
    assert 'dispatchEvent(new Event("input"' in html
    assert 'type="file"' in html and "FileReader" in html
    assert 'location.protocol === "file:"' in html
    assert ":focus-visible" in html
    assert "@media (prefers-reduced-motion: reduce)" in html


def test_no_native_dialogs(html):
    for forbidden in ("alert(", "confirm(", "prompt("):
        assert forbidden not in html
    assert "window.print" not in html


def test_storage_key_appears_once(html):
    assert '"session-planner.v1"' in html
    assert html.count("session-planner.v1") == 1


def test_no_external_hosts_beyond_fonts(html):
    hosts = {
        match.group(1).lower()
        for match in re.finditer(r"(?:src|href)\s*=\s*[\"'](?:https?:)?//([^/\"'?#]+)", html)
    }
    assert hosts <= {"fonts.googleapis.com", "fonts.gstatic.com"}, hosts


def test_data_is_embedded_not_inlined(html):
    assert "const DATA = {" in html
    assert "Two-week plan" in html
    # The content value exists only inside the DATA block.
    assert html.count("Two-week plan") == 1


# ---------------------------------------------------------------------------
# Content never leaks into code
# ---------------------------------------------------------------------------


def test_view_embedding_long_content_raises():
    long_value = "finish the quarterly review"
    spec = make_spec(
        tabs=[TabSpec(id="plan", label="Plan", view="<p>" + long_value + "</p>")]
    )
    with pytest.raises(ToolSpecError) as excinfo:
        render_single_file_tool(spec, {"plan": {"goal": long_value}})
    assert "view" in str(excinfo.value)


def test_view_embedding_long_content_in_nested_data_raises():
    long_value = "field notes from the session"
    spec = make_spec(
        tabs=[
            TabSpec(
                id="plan",
                label="Plan",
                view='<figure><figcaption>' + long_value + "</figcaption></figure>",
            )
        ]
    )
    with pytest.raises(ToolSpecError):
        render_single_file_tool(spec, {"a": [{"b": {"c": long_value}}]})


def test_short_data_values_may_appear_in_a_view():
    spec = make_spec(
        tabs=[TabSpec(id="plan", label="Plan", view="<p>Goal</p>")]
    )
    html_text = render_single_file_tool(spec, {"plan": {"goal": "Goal"}})
    assert lint_single_file_tool(html_text) == []


def test_storage_key_must_be_versioned():
    with pytest.raises(ToolSpecError):
        make_spec(storage_key="session-planner")


# ---------------------------------------------------------------------------
# The linter flags each broken gate once
# ---------------------------------------------------------------------------


def codes(findings: list[Finding]) -> list[str]:
    return [finding.code for finding in findings]


def test_finding_shape():
    finding = Finding(code="script.count", message="two scripts")
    assert finding.rule == "script.count"
    assert "script.count" in str(finding)


def test_lint_flags_two_scripts(html):
    broken = html.replace("<script>", "<script></script>\n  <script>", 1)
    findings = lint_single_file_tool(broken)
    assert "script.count" in codes(findings)
    assert codes(findings).count("script.count") == 1


def test_lint_flags_alert(html):
    broken = html.replace("<script>", '<script>\n  alert("nope");', 1)
    findings = lint_single_file_tool(broken)
    assert "dialog.native" in codes(findings)
    assert codes(findings).count("dialog.native") == 1


def test_lint_flags_bare_localstorage(html):
    broken = html.replace(
        'const STORAGE_KEY = "session-planner.v1";',
        'const STORAGE_KEY = "session-planner.v1";\n'
        '  var bare = window.localStorage.getItem("session-planner.v1");',
        1,
    )
    findings = lint_single_file_tool(broken)
    assert "storage.try" in codes(findings)
    assert codes(findings).count("storage.try") == 1


def test_lint_flags_clipboard_without_catch(html):
    broken = html.replace(".catch(failed)", "", 1)
    assert "clipboard.fallback" in codes(lint_single_file_tool(broken))


def test_lint_flags_foreign_host(html):
    broken = html.replace(
        "</head>",
        '</head>\n<script src="https://cdn.example.com/app.js"></script>',
        1,
    )
    found = codes(lint_single_file_tool(broken))
    assert "hosts.external" in found
    assert "file.self_contained" in found


def test_lint_flags_content_outside_data_block(html):
    broken = html.replace(
        '<div class="toast"',
        "<p>Two-week plan</p>\n  <div class=\"toast\"",
        1,
    )
    assert "content.engine" in codes(lint_single_file_tool(broken))


def test_lint_flags_missing_data_block(html):
    without = html.replace("const DATA = ", "const OTHER = ", 1)
    assert "data.block" in codes(lint_single_file_tool(without))


def test_lint_flags_malformed_data_block(html):
    broken = html.replace('const DATA = {', "const DATA = {oops", 1)
    assert "data.block" in codes(lint_single_file_tool(broken))


def test_lint_flags_missing_safe_area(html):
    broken = html.replace("env(safe-area-inset-top, 0px)", "0px")
    assert "layout.safe_area" in codes(lint_single_file_tool(broken))


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def test_load_data_reads_yaml_file(tmp_path):
    pytest.importorskip("yaml")
    path = tmp_path / "content.yaml"
    path.write_text("plan:\n  summary: Two-week plan\n  step: Ask\n", encoding="utf-8")
    assert load_data(path) == {"plan": {"summary": "Two-week plan", "step": "Ask"}}


def test_load_data_merges_a_directory(tmp_path):
    pytest.importorskip("yaml")
    (tmp_path / "a.yaml").write_text("plan:\n  step: Ask\n", encoding="utf-8")
    (tmp_path / "b.json").write_text('{"notes": {"body": "Draft"}}', encoding="utf-8")
    merged = load_data(tmp_path)
    assert merged == {"a": {"plan": {"step": "Ask"}}, "b": {"notes": {"body": "Draft"}}}


def test_spec_from_dict_round_trips():
    payload = {
        "name": "Session Planner",
        "tabs": [{"id": "plan", "label": "Plan", "view": "<p></p>"}],
        "storage_key": "session-planner.v1",
        "fonts": ["Newsreader", "Inter", "400;600"],
        "tokens": {"light": {"bg": "#ffffff"}, "dark": {"bg": "#000000"}},
        "features": ["copy", "dictation", "export", "restore", "two_tap_clear"],
    }
    spec = spec_from_dict(payload)
    assert spec.storage_key == "session-planner.v1"
    assert spec.features == set(FEATURE_ORDER)
    assert lint_single_file_tool(render_single_file_tool(spec, CONTENT)) == []


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _write_project(tmp_path: Path) -> tuple[Path, Path, Path]:
    spec = {
        "name": "Session Planner",
        "tabs": [
            {"id": "plan", "label": "Plan", "view": PLAN_VIEW},
            {"id": "notes", "label": "Notes", "view": NOTES_VIEW},
        ],
        "storage_key": "session-planner.v1",
        "fonts": ["Newsreader", "Inter", "400;600"],
        "tokens": {
            "light": {"bg": "#fbfaf7", "ink": "#171613"},
            "dark": {"bg": "#12130f", "ink": "#f4f2ec"},
        },
        "features": list(FEATURE_ORDER),
    }
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    data_dir = tmp_path / "content"
    data_dir.mkdir()
    (data_dir / "plan.yaml").write_text(
        "summary: Two-week plan\ngoal: Ship the tool\nstep: Ask\n", encoding="utf-8"
    )
    out_path = tmp_path / "out" / "tool.html"
    return spec_path, data_dir, out_path


def test_cli_builds_and_lints_clean(tmp_path):
    pytest.importorskip("yaml")
    spec_path, data_dir, out_path = _write_project(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.factory.build.single_file_tool",
            "--spec",
            str(spec_path),
            "--data",
            str(data_dir),
            "--out",
            str(out_path),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "lint: clean" in run.stdout
    written = out_path.read_text(encoding="utf-8")
    assert written.startswith("<!DOCTYPE html>")
    assert lint_single_file_tool(written) == []


def test_cli_refuses_unversioned_storage_key(tmp_path):
    spec_path, data_dir, out_path = _write_project(tmp_path)
    payload = json.loads(spec_path.read_text(encoding="utf-8"))
    payload["storage_key"] = "session-planner"
    spec_path.write_text(json.dumps(payload), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.factory.build.single_file_tool",
            "--spec",
            str(spec_path),
            "--data",
            str(data_dir),
            "--out",
            str(out_path),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode != 0
    assert "versioned" in (run.stdout + run.stderr)
    assert not out_path.exists()
