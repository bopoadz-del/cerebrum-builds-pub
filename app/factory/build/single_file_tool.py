"""Generator and lint gate for single-file education tools.

One ToolSpec plus track data renders a whole ``.html`` file: no build step, no
server, no bundler, no network. The module is the executable form of the skill
contract in ``app/factory/standards/skills/single_file_tool.md``.

    python -m app.factory.build.single_file_tool \
        --spec app/factory/examples/executive_programs.tool.json \
        --data <dir-of-track-yaml> --out factory_outputs/executive-programs/index.html
    python -m app.factory.build.single_file_tool --lint <file.html>

Content never enters code: ``render_single_file_tool`` refuses to emit a file
whose markup, ENGINE, VIEWS or EVENTS text contains a content string of 12+
characters, so the tool cannot drift into a hardcoded app.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

AUTHORED_BY = "codewhale exec"

__all__ = [
    "AUTHORED_BY",
    "Finding",
    "TabSpec",
    "Tokens",
    "ToolSpec",
    "ToolSpecError",
    "assert_no_content_in_code",
    "data_from_tracks",
    "lint_single_file_tool",
    "load_spec",
    "load_tracks",
    "main",
    "render_single_file_tool",
    "session_template",
]

#: Content strings shorter than this are labels, not content; they may appear in code.
MIN_CONTENT_LEN = 12

#: Six-session weekly template: (kind, label, minutes, day offset).
SESSION_TEMPLATE: tuple[tuple[str, str, int, int], ...] = (
    ("framework", "Framework session", 90, 0),
    ("case_prep", "Case preparation", 60, 1),
    ("case_class", "Case discussion", 120, 2),
    ("lab", "Applied lab", 90, 4),
    ("lab", "Applied lab", 90, 5),
    ("exam", "Week exam", 60, 6),
)

TAB_KINDS = ("grid", "prompt", "grade", "export")
FEATURE_FLAGS = ("copy", "dictation", "export", "restore", "two_tap_clear")


class ToolSpecError(ValueError):
    """Raised when a ToolSpec or its content cannot become a single-file tool."""


@dataclass
class Tokens:
    """Colour tokens: the only place literal colours may live."""

    light: dict
    dark: dict

    def __post_init__(self) -> None:
        if not isinstance(self.light, Mapping) or not self.light:
            raise ToolSpecError("Tokens.light must be a non-empty mapping of css variable to colour")
        if not isinstance(self.dark, Mapping) or not self.dark:
            raise ToolSpecError("Tokens.dark must be a non-empty mapping of css variable to colour")
        missing = [key for key in self.light if key not in self.dark]
        if missing:
            raise ToolSpecError(f"Tokens.dark is missing light keys: {sorted(missing)}")
        self.light = dict(self.light)
        self.dark = dict(self.dark)


@dataclass
class TabSpec:
    """One tab: a stable id, a human label and a view kind."""

    id: str
    label: str
    kind: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9-]*", str(self.id or "")):
            raise ToolSpecError(f"TabSpec.id must be lowercase-kebab, got {self.id!r}")
        if not str(self.label or "").strip():
            raise ToolSpecError(f"TabSpec.label is empty for tab {self.id!r}")
        if self.kind not in TAB_KINDS:
            raise ToolSpecError(f"TabSpec.kind must be one of {TAB_KINDS}, got {self.kind!r}")


@dataclass
class ToolSpec:
    """Everything the generator needs that is not content."""

    name: str
    app_key: str
    tabs: tuple[TabSpec, ...]
    fonts: tuple[str, str, str]
    tokens: Tokens
    features: set[str]

    def __post_init__(self) -> None:
        if not str(self.name or "").strip():
            raise ToolSpecError("ToolSpec.name is empty")
        if not re.fullmatch(r"[a-z][a-z0-9-]*", str(self.app_key or "")):
            raise ToolSpecError(f"ToolSpec.app_key must be lowercase-kebab, got {self.app_key!r}")
        self.tabs = tuple(self.tabs)
        if not self.tabs:
            raise ToolSpecError("ToolSpec.tabs must not be empty")
        seen: set[str] = set()
        for tab in self.tabs:
            if tab.id in seen:
                raise ToolSpecError(f"duplicate tab id {tab.id!r}")
            seen.add(tab.id)
        self.fonts = tuple(self.fonts)
        if len(self.fonts) != 3 or not all(str(part).strip() for part in self.fonts):
            raise ToolSpecError("ToolSpec.fonts must be (family, weights, google-fonts-query)")
        self.features = set(self.features or ())

    @property
    def store_key(self) -> str:
        """The one versioned localStorage key."""
        return f"{self.app_key}.v1"

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ToolSpec":
        if not isinstance(payload, Mapping):
            raise ToolSpecError("ToolSpec payload must be a mapping")
        tokens = payload.get("tokens") or {}
        if not isinstance(tokens, Mapping):
            raise ToolSpecError("ToolSpec.tokens must be a mapping with light/dark")
        tabs = payload.get("tabs") or []
        if not isinstance(tabs, (list, tuple)):
            raise ToolSpecError("ToolSpec.tabs must be a list")
        try:
            return cls(
                name=str(payload.get("name") or ""),
                app_key=str(payload.get("app_key") or ""),
                tabs=tuple(TabSpec(id=str(t.get("id")), label=str(t.get("label")), kind=str(t.get("kind"))) for t in tabs),
                fonts=tuple(str(part) for part in (payload.get("fonts") or ())),
                tokens=Tokens(light=dict(tokens.get("light") or {}), dark=dict(tokens.get("dark") or {})),
                features=set(str(f) for f in (payload.get("features") or ())),
            )
        except ToolSpecError:
            raise
        except (AttributeError, TypeError, ValueError) as exc:
            raise ToolSpecError(f"invalid ToolSpec payload: {exc}") from exc


@dataclass(frozen=True)
class Finding:
    """One failing contract line."""

    line: int
    detail: str

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.line}: {self.detail}"


# ---------------------------------------------------------------------------
# content helpers
# ---------------------------------------------------------------------------


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from a mapping or a dataclass/object alike."""
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _attr_any(obj: Any, names: Sequence[str], default: Any = None) -> Any:
    for name in names:
        value = _attr(obj, name)
        if value is not None and value != "":
            return value
    return default


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _seq(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _reading(entry: Any) -> dict:
    if isinstance(entry, str):
        return {"title": entry, "author": "", "chapters": ""}
    return {
        "title": _text(_attr(entry, "title")),
        "author": _text(_attr(entry, "author")),
        "chapters": _text(_attr(entry, "chapters")),
    }


def _sources(value: Any) -> list:
    out = []
    for entry in _seq(value):
        if isinstance(entry, Mapping):
            raw = entry.get("title") or entry.get("name") or entry.get("url")
            out.append(_text(raw if raw is not None else entry))
        else:
            out.append(_text(entry))
    return [item for item in out if item]


def _bands(value: Any) -> dict:
    out: dict = {}
    for key in ("A", "B", "C", "rewrite_below"):
        raw = _attr_any(value, (key, key.lower()))
        if raw is not None:
            out[key] = raw if isinstance(raw, (int, float)) else _text(raw)
    return out


def _criteria(value: Any, points_each: int) -> list:
    out = []
    for entry in _seq(value):
        out.append(
            {
                "name": _text(_attr(entry, "name")),
                "full_marks": _int(_attr(entry, "full_marks"), points_each),
            }
        )
    return out


def _weights(value: Any) -> dict:
    out: dict = {}
    for key in ("memos", "defenses", "capstone"):
        raw = _attr(value, key)
        if raw is not None:
            out[key] = raw if isinstance(raw, (int, float)) else _text(raw)
    if not out and isinstance(value, Mapping):
        out = {str(k): (v if isinstance(v, (int, float)) else _text(v)) for k, v in value.items()}
    return out


def _normalise_week(week: Any, term: Any) -> dict:
    case = _attr(week, "case") or {}
    deliv = _attr(week, "deliverable") or {}
    return {
        "number": _int(_attr(week, "number")),
        "theme": _text(_attr(week, "theme")),
        "term": _int(_attr(term, "number")),
        "term_name": _text(_attr(term, "name")),
        "term_outcome": _text(_attr(term, "outcome")),
        "defense_minutes": _int(_attr(term, "defense_minutes")),
        "readings": [_reading(entry) for entry in _seq(_attr(week, "readings"))],
        "case": {
            "title": _text(_attr(case, "title")),
            "decision_question": _text(_attr(case, "decision_question")),
            "public_sources": _sources(_attr(case, "public_sources")),
        },
        "deliverable": {
            "title": _text(_attr(deliv, "title")),
            "brief": _text(_attr(deliv, "brief")),
            "pages": _text(_attr(deliv, "pages")),
        },
    }


def _normalise_track(track: Any) -> dict:
    rubric = _attr(track, "rubric") or {}
    points_each = _int(_attr(rubric, "points_each"), 20) or 20
    terms = []
    for term in _seq(_attr(track, "terms")):
        terms.append(
            {
                "number": _int(_attr(term, "number")),
                "name": _text(_attr(term, "name")),
                "outcome": _text(_attr(term, "outcome")),
                "defense_minutes": _int(_attr(term, "defense_minutes")),
                "weeks": [_normalise_week(week, term) for week in _seq(_attr(term, "weeks"))],
            }
        )
    length_weeks = _int(_attr(track, "length_weeks")) or sum(len(term["weeks"]) for term in terms)
    return {
        "id": _text(_attr(track, "id")),
        "name": _text(_attr(track, "name")) or _text(_attr(track, "id")),
        "audience": _text(_attr(track, "audience")),
        "length_weeks": length_weeks,
        "hours_per_week": _int(_attr(track, "hours_per_week")),
        "rubric": {
            "points_each": points_each,
            "bands": _bands(_attr(rubric, "bands")),
            "criteria": _criteria(_attr(rubric, "criteria"), points_each),
        },
        "weights": _weights(_attr(track, "weights")),
        "terms": terms,
    }


def session_template() -> tuple[tuple[str, str, int, int], ...]:
    """The six-session weekly template, in order."""
    return SESSION_TEMPLATE


def data_from_tracks(tracks: Iterable[Any]) -> dict:
    """Build the ``{"programs": [...], "sessions": [...]}`` content payload."""
    programs = []
    sessions = []
    for raw in tracks:
        program = _normalise_track(raw)
        programs.append(program)
        length_weeks = program["length_weeks"]
        plan = [week["number"] for term in program["terms"] for week in term["weeks"]]
        while len(plan) < length_weeks:
            plan.append(len(plan) + 1)
        for week in (plan[:length_weeks] if length_weeks else plan):
            for order, (kind, label, minutes, day_offset) in enumerate(SESSION_TEMPLATE, start=1):
                sessions.append(
                    {
                        "id": f"{program['id']}-w{week:02d}-s{order}",
                        "program_id": program["id"],
                        "week": week,
                        "order": order,
                        "kind": kind,
                        "label": label,
                        "minutes": minutes,
                        "day_offset": day_offset,
                    }
                )
    return {"programs": programs, "sessions": sessions}


# ---------------------------------------------------------------------------
# yaml / spec loading
# ---------------------------------------------------------------------------


def _yaml_load(path: Path) -> Any:
    try:
        import yaml  # noqa: PLC0415 - optional at import time
    except ModuleNotFoundError as exc:  # pragma: no cover - environment guard
        raise ToolSpecError("PyYAML is required to read track packs") from exc
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _load_track_file(path: Path) -> Any:
    """Load one Track.v1 pack through the kernel, falling back to plain YAML."""
    loader = None
    try:  # pragma: no cover - depends on the surrounding checkout
        from app.cerebrum_product_kernel.programs import load_track as kernel_load_track

        loader = kernel_load_track
    except Exception:  # noqa: BLE001 - kernel is optional for standalone use
        loader = None
    if loader is not None:
        try:
            return loader(str(path))
        except TypeError:
            return loader(path)
    return _yaml_load(path)


def load_tracks(directory: str | Path) -> list:
    """Load every ``*.yaml``/``*.yml`` track pack in ``directory``."""
    root = Path(directory)
    if not root.is_dir():
        raise ToolSpecError(f"track pack directory not found: {root}")
    files = sorted(root.glob("*.yaml")) + sorted(root.glob("*.yml"))
    if not files:
        raise ToolSpecError(f"no track YAML found in {root}")
    return [_load_track_file(path) for path in files]


def load_spec(path: str | Path) -> ToolSpec:
    """Load a ToolSpec from JSON."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return ToolSpec.from_dict(payload)


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------


def _esc_html(value: Any) -> str:
    text = _text(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _json_literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _css_declarations(values: Mapping[str, Any], indent: str = "  ") -> str:
    lines = []
    for key, value in values.items():
        name = str(key).replace("_", "-")
        lines.append(f"{indent}--{name}: {_text(value)};")
    return "\n".join(lines)


_STYLE_CSS = """:root{
  --font-sans: "__FONT_FAMILY__", system-ui, -apple-system, "Segoe UI", Arial, sans-serif;
  --radius: 10px;
__LIGHT__
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
__DARK__
    color-scheme: dark;
  }
}
:root[data-theme="dark"]{
__DARK__
  color-scheme: dark;
}
*,*::before,*::after{box-sizing:border-box}
html,body{margin:0;padding:0}
html{-webkit-text-size-adjust:100%}
body{background:var(--bg);color:var(--text);font-family:var(--font-sans);font-size:16px;line-height:1.5;min-height:100vh}
body::before{content:"";position:fixed;top:0;left:0;right:0;height:env(safe-area-inset-top,0px);background:var(--surface);z-index:30;pointer-events:none}
[hidden]{display:none !important}
.program-bar{position:sticky;top:0;z-index:20;background:var(--surface);border-bottom:1px solid var(--line);padding-top:env(safe-area-inset-top,0px)}
.program-bar,.tabstrip,main{padding-left:max(16px, env(safe-area-inset-left,0px));padding-right:max(16px, env(safe-area-inset-right,0px))}
.program-inner{display:flex;align-items:baseline;gap:10px;min-width:0;padding:10px 0}
.program-name{margin:0;font-size:17px;font-weight:600;min-width:0;overflow-wrap:anywhere}
.program-meta{margin-left:auto;color:var(--muted);font-size:13px;white-space:nowrap;min-width:0}
.tabstrip{display:flex;gap:6px;overflow-x:auto;padding-top:8px;padding-bottom:8px;background:var(--surface);border-bottom:1px solid var(--line)}
.tab{flex:0 0 auto;min-width:0;font:inherit;font-size:14px;padding:7px 13px;border-radius:999px;border:1px solid var(--line);background:var(--surface);color:var(--muted);cursor:pointer}
.tab[aria-selected="true"]{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
main{max-width: 760px;margin:0 auto;padding-top:16px;padding-bottom:56px}
.stack{display:flex;flex-direction:column;gap:12px}
.stack>*{min-width:0}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;min-width:0}
.row>*{min-width:0}
.grid{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(130px,1fr))}
.grid>*{min-width:0}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:14px;min-width:0}
.card p{margin:0}
.card-title{margin:0;font-size:15px;font-weight:600;min-width:0}
.muted{color:var(--muted)}
.small{font-size:13px}
.week-cell{display:flex;flex-direction:column;gap:2px;text-align:left;min-width:0;padding:9px 10px;border-radius:9px;border:1px solid var(--line);background:var(--bg);color:var(--text);font:inherit;font-size:13px;cursor:pointer}
.week-no{font-weight:600}
.week-theme{color:var(--muted);overflow-wrap:anywhere}
button{font:inherit;font-size:14px;padding:8px 13px;border-radius:9px;border:1px solid var(--line);background:var(--surface);color:var(--text);cursor:pointer;min-width:0}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
button.danger{border-color:var(--danger);color:var(--danger)}
button:focus-visible,.tab:focus-visible,a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
textarea:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
input[type="number"],input[type="text"],textarea,select{font:inherit;font-size:14px;color:var(--text);background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:7px 9px;width:100%;min-width:0}
textarea{min-height:96px;resize:vertical}
.picker{width:auto;max-width:100%}
.score{width:66px}
.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);min-width:0}
th{color:var(--muted);font-weight:600;white-space:nowrap}
pre{margin:0;padding:10px;border:1px solid var(--line);border-radius:9px;background:var(--bg);font-size:12px;line-height:1.45;white-space:pre-wrap;overflow-wrap:anywhere;max-height:360px;overflow-y:auto}
a{color:var(--accent)}
.btn{display:inline-block;font-size:14px;padding:8px 13px;border-radius:9px;border:1px solid var(--line);background:var(--surface);color:var(--text);text-decoration:none;min-width:0}
.toast{position:fixed;left:50%;bottom:max(16px, env(safe-area-inset-bottom,0px));transform:translateX(-50%);z-index:40;padding:9px 15px;border-radius:999px;background:var(--text);color:var(--surface);font-size:13px;opacity:0;transition:opacity 150ms ease;pointer-events:none}
.toast.show{opacity:1}
@media (prefers-reduced-motion: reduce){
  *{transition:none !important;animation:none !important}
}
@media (max-width: 400px){
  .grid{grid-template-columns:1fr}
  .program-meta{display:none}
  .score{width:56px}
}"""


_DATA_JS = "/* DATA */\nconst DATA = __DATA__;"


_STATE_JS = """/* STATE */
const STORE_KEY = "__STORE_KEY__";
const FEATURES = __FEATURES__;
const VIEW_KINDS = __VIEW_KINDS__;

const STATE = {
  tab: "",
  program: 0,
  week: 0,
  session: 0,
  scores: {},
  notes: {}
};

let toastTimer = 0;

function saveState() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({
      tab: STATE.tab,
      program: STATE.program,
      week: STATE.week,
      session: STATE.session,
      scores: STATE.scores,
      notes: STATE.notes
    }));
  } catch (err) {
    return;
  }
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (!raw) {
      return;
    }
    const saved = JSON.parse(raw);
    if (!saved || typeof saved !== "object") {
      return;
    }
    if (typeof saved.tab === "string") { STATE.tab = saved.tab; }
    if (typeof saved.program === "number") { STATE.program = saved.program; }
    if (typeof saved.week === "number") { STATE.week = saved.week; }
    if (typeof saved.session === "number") { STATE.session = saved.session; }
    if (saved.scores && typeof saved.scores === "object") { STATE.scores = saved.scores; }
    if (saved.notes && typeof saved.notes === "object") { STATE.notes = saved.notes; }
  } catch (err) {
    STATE.scores = {};
    STATE.notes = {};
    return;
  }
}

function forgetState() {
  try {
    localStorage.removeItem(STORE_KEY);
  } catch (err) {
    return;
  }
  STATE.scores = {};
  STATE.notes = {};
}"""


_ENGINE_JS = """/* ENGINE */
function on(flag) {
  return FEATURES[flag] === true;
}

function programs() {
  return DATA.programs || [];
}

function programById(id) {
  const list = programs();
  for (let i = 0; i < list.length; i += 1) {
    if (list[i].id === id) { return list[i]; }
  }
  return null;
}

function currentProgram() {
  const list = programs();
  if (!list.length) { return null; }
  const index = Math.min(Math.max(STATE.program, 0), list.length - 1);
  return list[index];
}

function weeksOf(program) {
  const out = [];
  if (!program) { return out; }
  const terms = program.terms || [];
  for (let t = 0; t < terms.length; t += 1) {
    const term = terms[t];
    const weeks = term.weeks || [];
    for (let w = 0; w < weeks.length; w += 1) { out.push(weeks[w]); }
  }
  return out;
}

function weekOf(program, number) {
  const weeks = weeksOf(program);
  for (let i = 0; i < weeks.length; i += 1) {
    if (weeks[i].number === number) { return weeks[i]; }
  }
  return weeks.length ? weeks[0] : null;
}

function currentWeek() {
  return weekOf(currentProgram(), STATE.week);
}

function sessionsFor(programId, weekNumber) {
  const all = DATA.sessions || [];
  const out = [];
  for (let i = 0; i < all.length; i += 1) {
    if (all[i].program_id === programId && all[i].week === weekNumber) { out.push(all[i]); }
  }
  return out;
}

function currentSession() {
  const program = currentProgram();
  if (!program) { return null; }
  const list = sessionsFor(program.id, STATE.week);
  if (!list.length) { return null; }
  return list[Math.min(Math.max(STATE.session, 0), list.length - 1)];
}

function pad(value, size) {
  let text = String(value);
  while (text.length < size) { text = "0" + text; }
  return text;
}

function weekKey(programId, weekNumber) {
  return programId + "-w" + pad(weekNumber, 2);
}

function cellKey(programId, weekNumber, index) {
  return weekKey(programId, weekNumber) + "-c" + index;
}

function notesKey() {
  const program = currentProgram();
  if (!program) { return "none"; }
  return weekKey(program.id, STATE.week);
}

function criteriaOf(program) {
  const rubric = (program && program.rubric) || {};
  return rubric.criteria || [];
}

function pointsEach(program) {
  const rubric = (program && program.rubric) || {};
  const value = Number(rubric.points_each);
  return isFinite(value) && value > 0 ? value : 20;
}

function scoreOf(programId, weekNumber, index) {
  const raw = STATE.scores[cellKey(programId, weekNumber, index)];
  if (raw === null || raw === undefined || raw === "") { return null; }
  const value = Number(raw);
  return isFinite(value) ? value : null;
}

function weekScore(program, weekNumber) {
  const criteria = criteriaOf(program);
  let total = 0;
  let filled = 0;
  for (let i = 0; i < criteria.length; i += 1) {
    const value = scoreOf(program.id, weekNumber, i);
    if (value !== null) { total += value; filled += 1; }
  }
  return {
    total: total,
    possible: criteria.length * pointsEach(program),
    filled: filled,
    count: criteria.length
  };
}

function threshold(value) {
  if (typeof value === "number") { return value; }
  const text = value === undefined || value === null ? "" : String(value);
  const match = text.match(/-?[0-9]+(\\.[0-9]+)?/);
  return match ? Number(match[0]) : null;
}

function bandFor(program, total) {
  const rubric = (program && program.rubric) || {};
  const bands = rubric.bands || {};
  const a = threshold(bands.A);
  const b = threshold(bands.B);
  const c = threshold(bands.C);
  if (a !== null && total >= a) { return "A"; }
  if (b !== null && total >= b) { return "B"; }
  if (c !== null && total >= c) { return "C"; }
  return "rewrite";
}

function sourceLines(item) {
  const value = item && item.public_sources;
  if (!value) { return []; }
  if (Array.isArray(value)) {
    return value.map(function (entry) { return String(entry); });
  }
  return [String(value)];
}

function readingLines(week) {
  const readings = (week && week.readings) || [];
  return readings.map(function (reading) {
    const parts = [];
    if (reading.title) { parts.push(String(reading.title)); }
    if (reading.author) { parts.push(String(reading.author)); }
    if (reading.chapters) { parts.push(String(reading.chapters)); }
    return parts.join(" / ");
  });
}

function buildPrompt() {
  const program = currentProgram();
  const week = currentWeek();
  if (!program || !week) { return ""; }
  const session = currentSession();
  const lines = [];
  lines.push(program.name + " - week " + week.number);
  lines.push("Term " + week.term + " - " + week.term_name);
  lines.push("Theme: " + week.theme);
  if (session) {
    lines.push("Block " + session.order + " - " + session.label + " (" + session.minutes + " minutes, day " + session.day_offset + ")");
  }
  lines.push("");
  lines.push("Readings");
  const readings = readingLines(week);
  for (let i = 0; i < readings.length; i += 1) {
    lines.push("  " + (i + 1) + ". " + readings[i]);
  }
  lines.push("");
  lines.push("Case: " + week.case.title);
  if (week.case.decision_question) { lines.push("Decision question: " + week.case.decision_question); }
  const sources = sourceLines(week.case);
  for (let s = 0; s < sources.length; s += 1) {
    lines.push("Source " + (s + 1) + ": " + sources[s]);
  }
  lines.push("");
  lines.push("Deliverable: " + week.deliverable.title);
  if (week.deliverable.brief) { lines.push(week.deliverable.brief); }
  if (week.deliverable.pages) { lines.push("Length: " + week.deliverable.pages + " pages"); }
  lines.push("");
  lines.push("Graded against: " + criteriaOf(program).map(function (item) {
    return item.name + " (" + item.full_marks + ")";
  }).join(", "));
  if (week.defense_minutes) {
    lines.push("Defense slot: " + week.defense_minutes + " minutes; outcome: " + week.term_outcome);
  }
  return lines.join("\\n");
}

function weight(program, name) {
  const weights = (program && program.weights) || {};
  const value = weights[name];
  return value === undefined || value === null ? "" : String(value);
}

function buildRecord() {
  const scores = {};
  const noteOut = {};
  const scoreKeys = Object.keys(STATE.scores);
  for (let i = 0; i < scoreKeys.length; i += 1) { scores[scoreKeys[i]] = STATE.scores[scoreKeys[i]]; }
  const noteKeys = Object.keys(STATE.notes);
  for (let n = 0; n < noteKeys.length; n += 1) { noteOut[noteKeys[n]] = STATE.notes[noteKeys[n]]; }
  return {
    app: STORE_KEY,
    version: 1,
    exported_at: new Date().toISOString(),
    programs: programs().map(function (program) { return program.id; }),
    scores: scores,
    notes: noteOut
  };
}

function toJSON() {
  return JSON.stringify(buildRecord(), null, 2);
}

function toMarkdown() {
  const lines = [];
  lines.push("# Executive program record");
  lines.push("");
  const all = programs();
  for (let i = 0; i < all.length; i += 1) {
    const program = all[i];
    lines.push("## " + program.name);
    lines.push("");
    lines.push("- Audience: " + program.audience);
    lines.push("- Length: " + program.length_weeks + " weeks, " + program.hours_per_week + " hours per week");
    lines.push("- Weights: memos " + weight(program, "memos") + ", defenses " + weight(program, "defenses") + ", capstone " + weight(program, "capstone"));
    lines.push("");
    const criteria = criteriaOf(program);
    const header = ["Week", "Theme"];
    for (let c = 0; c < criteria.length; c += 1) { header.push(criteria[c].name); }
    header.push("Total");
    header.push("Band");
    lines.push("| " + header.join(" | ") + " |");
    const rule = [];
    for (let r = 0; r < header.length; r += 1) { rule.push("---"); }
    lines.push("| " + rule.join(" | ") + " |");
    const weeks = weeksOf(program);
    for (let w = 0; w < weeks.length; w += 1) {
      const week = weeks[w];
      const row = [String(week.number), week.theme];
      for (let c = 0; c < criteria.length; c += 1) {
        const value = scoreOf(program.id, week.number, c);
        row.push(value === null ? "" : String(value));
      }
      const score = weekScore(program, week.number);
      row.push(score.total + " / " + score.possible);
      row.push(bandFor(program, score.total));
      lines.push("| " + row.join(" | ") + " |");
    }
    lines.push("");
    const noteNames = Object.keys(STATE.notes);
    for (let n = 0; n < noteNames.length; n += 1) {
      if (noteNames[n].indexOf(program.id) !== 0) { continue; }
      lines.push("- " + noteNames[n] + ": " + STATE.notes[noteNames[n]]);
    }
    lines.push("");
  }
  return lines.join("\\n");
}"""


_VIEWS_JS = """/* VIEWS */
function esc(value) {
  const text = value === undefined || value === null ? "" : String(value);
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(message) {
  const element = document.getElementById("toast");
  if (!element) { return; }
  element.textContent = message;
  element.classList.add("show");
  if (toastTimer) { window.clearTimeout(toastTimer); }
  toastTimer = window.setTimeout(function () {
    element.classList.remove("show");
    toastTimer = 0;
  }, 2200);
}

function viewFor(tabId) {
  const kind = VIEW_KINDS[tabId] || "";
  if (kind === "prompt") { return viewPrompt(); }
  if (kind === "grade") { return viewGrade(); }
  if (kind === "export") { return viewExport(); }
  return viewGrid();
}

function viewGrid() {
  const list = programs();
  if (!list.length) {
    return '<div class="card">No programs are bundled in this tool.</div>';
  }
  const blocks = [];
  for (let i = 0; i < list.length; i += 1) {
    const program = list[i];
    const weeks = weeksOf(program);
    const cells = [];
    for (let w = 0; w < weeks.length; w += 1) {
      const week = weeks[w];
      cells.push('<button type="button" class="week-cell" data-action="goto-week" data-week="' + esc(week.number) + '"><span class="week-no">Week ' + esc(week.number) + '</span><span class="week-theme">' + esc(week.theme) + '</span></button>');
    }
    const criteria = criteriaOf(program).map(function (item) {
      return esc(item.name) + " (" + esc(item.full_marks) + ")";
    }).join(", ");
    blocks.push(
      '<section class="card stack">' +
        '<h2 class="card-title">' + esc(program.name) + '</h2>' +
        '<p class="small muted">' + esc(program.audience) + '</p>' +
        '<p class="small muted">' + esc(program.length_weeks) + ' weeks at ' + esc(program.hours_per_week) + ' hours per week</p>' +
        '<p class="small muted">Criteria: ' + criteria + '</p>' +
        '<div class="grid">' + cells.join("") + '</div>' +
      '</section>'
    );
  }
  return blocks.join("");
}

function viewPrompt() {
  const program = currentProgram();
  if (!program) {
    return '<div class="card">No programs are bundled in this tool.</div>';
  }
  const weeks = weeksOf(program);
  const week = currentWeek();
  const options = weeks.map(function (item) {
    const selected = week && item.number === week.number ? ' selected' : '';
    return '<option value="' + esc(item.number) + '"' + selected + '>Week ' + esc(item.number) + ' - ' + esc(item.theme) + '</option>';
  }).join("");
  const list = sessionsFor(program.id, week ? week.number : 0);
  const session = currentSession();
  const sessionOptions = list.map(function (item) {
    const selected = session && item.order === session.order ? ' selected' : '';
    return '<option value="' + esc(item.order) + '"' + selected + '>' + esc(item.label) + ' (' + esc(item.minutes) + ' min)</option>';
  }).join("");
  const value = STATE.notes[notesKey()] || "";
  const parts = [];
  parts.push('<section class="card stack">');
  parts.push('<h2 class="card-title">' + esc(program.name) + '</h2>');
  parts.push('<div class="row">' +
    '<label class="small muted" for="session-week">Week</label>' +
    '<select id="session-week" class="picker">' + options + '</select>' +
    '<label class="small muted" for="session-slot">Block</label>' +
    '<select id="session-slot" class="picker">' + sessionOptions + '</select>' +
    '</div>');
  parts.push('<pre id="session-prompt">' + esc(buildPrompt()) + '</pre>');
  parts.push('<div class="row"><button type="button" class="primary" data-action="copy-prompt">Copy prompt</button></div>');
  parts.push('</section>');
  if (on("dictation")) {
    parts.push('<section class="card stack">');
    parts.push('<h2 class="card-title">Notes</h2>');
    parts.push('<p class="small muted">' + esc(week ? week.theme : "") + '</p>');
    parts.push('<textarea id="notes-input" rows="5">' + esc(value) + '</textarea>');
    parts.push('<div class="row">' +
      '<button type="button" id="dictate-btn" data-action="dictate" hidden>Start dictation</button>' +
      '<button type="button" data-action="save-notes">Save note</button>' +
      '</div>');
    parts.push('</section>');
  }
  return parts.join("");
}

function viewGrade() {
  const program = currentProgram();
  if (!program) {
    return '<div class="card">No programs are bundled in this tool.</div>';
  }
  const weeks = weeksOf(program);
  const criteria = criteriaOf(program);
  const each = pointsEach(program);
  const head = ['<th scope="col">Week</th>', '<th scope="col">Theme</th>'];
  for (let c = 0; c < criteria.length; c += 1) {
    head.push('<th scope="col">' + esc(criteria[c].name) + ' <span class="muted">/ ' + esc(criteria[c].full_marks) + '</span></th>');
  }
  head.push('<th scope="col">Total</th>');
  head.push('<th scope="col">Band</th>');
  const rows = [];
  for (let w = 0; w < weeks.length; w += 1) {
    const week = weeks[w];
    const key = weekKey(program.id, week.number);
    const cells = ['<th scope="row">' + esc(week.number) + '</th>', '<td>' + esc(week.theme) + '</td>'];
    for (let c = 0; c < criteria.length; c += 1) {
      const value = scoreOf(program.id, week.number, c);
      cells.push('<td><input type="number" class="score" id="' + esc("score-" + key + "-" + c) + '" data-score="1" data-program="' + esc(program.id) + '" data-week="' + esc(week.number) + '" data-index="' + esc(c) + '" min="0" max="' + esc(each) + '" step="1" inputmode="numeric" value="' + (value === null ? "" : esc(value)) + '"></td>');
    }
    const score = weekScore(program, week.number);
    cells.push('<td id="' + esc("total-" + key) + '" data-total-key="' + esc(key) + '">' + esc(score.total) + ' / ' + esc(score.possible) + '</td>');
    cells.push('<td id="' + esc("band-" + key) + '" data-band-key="' + esc(key) + '">' + esc(bandFor(program, score.total)) + '</td>');
    rows.push('<tr>' + cells.join("") + '</tr>');
  }
  return '<section class="card stack">' +
    '<h2 class="card-title">' + esc(program.name) + '</h2>' +
    '<p class="small muted">Each criterion is scored from 0 to ' + esc(each) + '; totals and bands follow the program rubric.</p>' +
    '<div class="wrap"><table><thead><tr>' + head.join("") + '</tr></thead><tbody>' + rows.join("") + '</tbody></table></div>' +
    '</section>';
}

function viewExport() {
  const parts = [];
  if (on("copy") || on("export")) {
    parts.push('<section class="card stack">');
    parts.push('<h2 class="card-title">Copy</h2>');
    parts.push('<div class="row">' +
      '<button type="button" class="primary" data-action="copy-markdown">Copy as Markdown</button>' +
      '<button type="button" data-action="copy-json">Copy as JSON</button>' +
      '</div>');
    parts.push('<pre id="export-markdown">' + esc(toMarkdown()) + '</pre>');
    parts.push('</section>');
  }
  if (location.protocol === "file:") {
    parts.push('<section class="card stack">');
    parts.push('<h2 class="card-title">Download</h2>');
    parts.push('<div class="row">' +
      '<a class="btn" id="download-md" href="#" download="gradebook.md">Download Markdown</a>' +
      '<a class="btn" id="download-json" href="#" download="gradebook.json">Download JSON</a>' +
      '</div>');
    parts.push('<p class="small muted">Downloads are offered because this file is open from disk.</p>');
    parts.push('</section>');
  }
  if (on("restore")) {
    parts.push('<section class="card stack">');
    parts.push('<h2 class="card-title">Restore</h2>');
    parts.push('<textarea id="restore-input" rows="4" placeholder="Paste an exported JSON record"></textarea>');
    parts.push('<div class="row">' +
      '<button type="button" data-action="restore-paste">Restore from paste</button>' +
      '<label class="small muted" for="restore-file">or read a file</label>' +
      '<input type="file" id="restore-file" accept="application/json,.json,.md,.txt">' +
      '</div>');
    parts.push('</section>');
  }
  if (on("two_tap_clear")) {
    parts.push('<section class="card stack">');
    parts.push('<h2 class="card-title">Clear</h2>');
    parts.push('<p class="small muted">Clears every score and note stored on this device.</p>');
    parts.push('<div class="row"><button type="button" class="danger" id="clear-all" data-action="clear-all">Clear scores and notes</button></div>');
    parts.push('</section>');
  }
  return parts.join("");
}"""


_EVENTS_JS = """/* EVENTS */
function bindEvents(root) {
  if (!root) { return; }
  root.addEventListener("click", onClick);
  root.addEventListener("change", onChange);
  root.addEventListener("input", onInput);
}

function onClick(event) {
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    STATE.tab = tab.getAttribute("data-tab") || "";
    STATE.session = 0;
    saveState();
    render();
    return;
  }
  const trigger = event.target.closest("[data-action]");
  if (!trigger) { return; }
  const action = trigger.getAttribute("data-action");
  if (action === "goto-week") {
    STATE.week = Number(trigger.getAttribute("data-week")) || STATE.week;
    STATE.session = 0;
    const promptTab = tabIdForKind("prompt");
    if (promptTab) { STATE.tab = promptTab; }
    saveState();
    render();
    return;
  }
  if (action === "copy-prompt") { copyText(buildPrompt()); return; }
  if (action === "copy-markdown") { copyText(toMarkdown()); return; }
  if (action === "copy-json") { copyText(toJSON()); return; }
  if (action === "save-notes") { saveState(); toast("Note saved"); return; }
  if (action === "dictate") { startDictation(); return; }
  if (action === "restore-paste") { restoreFromTextarea(); return; }
  if (action === "clear-all") { clearAll(trigger); return; }
}

function onChange(event) {
  const element = event.target;
  if (!element || !element.id) { return; }
  if (element.id === "session-week") {
    STATE.week = Number(element.value) || STATE.week;
    STATE.session = 0;
    saveState();
    render();
    return;
  }
  if (element.id === "session-slot") {
    STATE.session = Number(element.value) || 0;
    saveState();
    render();
    return;
  }
  if (element.id === "restore-file") { readRestoreFile(element); return; }
}

function onInput(event) {
  const element = event.target;
  if (!element) { return; }
  if (element.hasAttribute && element.hasAttribute("data-score")) {
    const index = Number(element.getAttribute("data-index"));
    const programId = element.getAttribute("data-program");
    const weekNumber = Number(element.getAttribute("data-week"));
    const key = cellKey(programId, weekNumber, index);
    const value = element.value === "" ? null : Number(element.value);
    if (value === null || !isFinite(value)) {
      delete STATE.scores[key];
    } else {
      STATE.scores[key] = Math.min(Math.max(value, 0), pointsEach(programById(programId)));
    }
    saveState();
    refreshTotals(programId);
    return;
  }
  if (element.id === "notes-input") {
    STATE.notes[notesKey()] = element.value;
    saveState();
  }
}

function tabIdForKind(kind) {
  const ids = Object.keys(VIEW_KINDS);
  for (let i = 0; i < ids.length; i += 1) {
    if (VIEW_KINDS[ids[i]] === kind) { return ids[i]; }
  }
  return "";
}

function refreshTotals(programId) {
  const program = programById(programId);
  if (!program) { return; }
  const weeks = weeksOf(program);
  for (let i = 0; i < weeks.length; i += 1) {
    const week = weeks[i];
    const key = weekKey(program.id, week.number);
    const score = weekScore(program, week.number);
    const totalCell = document.querySelector('[data-total-key="' + key + '"]');
    if (totalCell) { totalCell.textContent = score.total + " / " + score.possible; }
    const bandCell = document.querySelector('[data-band-key="' + key + '"]');
    if (bandCell) { bandCell.textContent = bandFor(program, score.total); }
  }
}

function copyText(text) {
  const done = function () { toast("Copied"); };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(String(text)).then(done).catch(function () {
      fallbackCopy(text, done);
    });
    return;
  }
  fallbackCopy(text, done);
}

function fallbackCopy(text, done) {
  const field = document.createElement("textarea");
  field.value = String(text);
  field.setAttribute("readonly", "readonly");
  field.style.position = "fixed";
  field.style.top = "-1000px";
  document.body.appendChild(field);
  field.select();
  try {
    document.execCommand("copy");
  } catch (err) {
    toast("Copy failed");
  }
  document.body.removeChild(field);
  done();
}

function restoreFromTextarea() {
  const field = document.getElementById("restore-input");
  if (!field) { return; }
  applyRestore(field.value);
}

function readRestoreFile(element) {
  const file = element.files && element.files[0];
  if (!file) { return; }
  const reader = new FileReader();
  reader.onload = function () { applyRestore(String(reader.result || "")); };
  reader.onerror = function () { toast("Could not read that file"); };
  reader.readAsText(file);
}

function applyRestore(text) {
  let parsed = null;
  try {
    parsed = JSON.parse(String(text || ""));
  } catch (err) {
    toast("Restore failed: paste an exported JSON record");
    return;
  }
  if (!parsed || typeof parsed !== "object") {
    toast("Restore failed");
    return;
  }
  if (parsed.scores && typeof parsed.scores === "object") { STATE.scores = parsed.scores; }
  if (parsed.notes && typeof parsed.notes === "object") { STATE.notes = parsed.notes; }
  saveState();
  render();
  toast("Restored");
}

function clearAll(trigger) {
  const armed = trigger.getAttribute("data-armed") === "1";
  if (!armed) {
    trigger.setAttribute("data-armed", "1");
    trigger.textContent = "Tap again to confirm";
    window.setTimeout(function () {
      trigger.setAttribute("data-armed", "0");
      trigger.textContent = "Clear scores and notes";
    }, 4000);
    return;
  }
  forgetState();
  render();
  toast("Cleared");
}

function speechEngine() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function refreshDictation() {
  const button = document.getElementById("dictate-btn");
  if (!button) { return; }
  button.hidden = !speechEngine();
}

function startDictation() {
  const Engine = speechEngine();
  const button = document.getElementById("dictate-btn");
  if (!Engine) {
    if (button) { button.hidden = true; }
    toast("Dictation is not supported here");
    return;
  }
  const target = document.getElementById("notes-input");
  if (!target) { return; }
  const recognizer = new Engine();
  recognizer.continuous = true;
  recognizer.interimResults = false;
  recognizer.onresult = function (event) {
    let heard = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      if (event.results[i].isFinal) { heard += event.results[i][0].transcript; }
    }
    if (!heard) { return; }
    const addition = heard.trim();
    target.value = target.value ? target.value + " " + addition : addition;
    target.dispatchEvent(new Event("input", { bubbles: true }));
  };
  recognizer.onerror = function () {
    if (button) { button.hidden = true; }
    toast("Dictation stopped");
  };
  try {
    recognizer.start();
    toast("Listening");
  } catch (err) {
    if (button) { button.hidden = true; }
    toast("Dictation unavailable");
  }
}"""


_INIT_JS = """/* INIT */
function syncTabs() {
  const tabs = document.querySelectorAll("[data-tab]");
  for (let i = 0; i < tabs.length; i += 1) {
    const id = tabs[i].getAttribute("data-tab");
    tabs[i].setAttribute("aria-selected", id === STATE.tab ? "true" : "false");
  }
}

function primeDownloads() {
  if (location.protocol !== "file:") { return; }
  const markdown = document.getElementById("download-md");
  const jsonLink = document.getElementById("download-json");
  if (markdown) { markdown.href = URL.createObjectURL(new Blob([toMarkdown()], { type: "text/markdown" })); }
  if (jsonLink) { jsonLink.href = URL.createObjectURL(new Blob([toJSON()], { type: "application/json" })); }
}

function render() {
  const root = document.getElementById("view-root");
  if (!root) { return; }
  const program = currentProgram();
  const nameElement = document.getElementById("program-name");
  const metaElement = document.getElementById("program-meta");
  if (nameElement) { nameElement.textContent = program ? program.name : "Programs"; }
  if (metaElement) {
    metaElement.textContent = program ? program.length_weeks + " weeks - " + program.hours_per_week + " hours/week" : "";
  }
  root.innerHTML = viewFor(STATE.tab);
  syncTabs();
  refreshDictation();
  primeDownloads();
}

function init() {
  loadState();
  const tabIds = Object.keys(VIEW_KINDS);
  if (!STATE.tab || !VIEW_KINDS[STATE.tab]) { STATE.tab = tabIds.length ? tabIds[0] : ""; }
  if (programs().length) {
    STATE.program = Math.min(Math.max(STATE.program, 0), programs().length - 1);
    const weeks = weeksOf(currentProgram());
    let known = false;
    for (let i = 0; i < weeks.length; i += 1) {
      if (weeks[i].number === STATE.week) { known = true; }
    }
    if (!known) { STATE.week = weeks.length ? weeks[0].number : 0; }
  }
  bindEvents(document.getElementById("app"));
  render();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}"""


_DOC = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<meta name="claude:viewport-fit-sides" content="cover">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="generator" content="__GENERATOR__">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?__FONT_QUERY__&amp;display=swap">
<style>
__STYLE__
</style>
</head>
<body>
<div id="app">
<header class="program-bar">
<div class="program-inner">
<h1 class="program-name" id="program-name"></h1>
<span class="program-meta" id="program-meta"></span>
</div>
</header>
<div class="tabstrip" role="tablist" aria-label="Views">
__TABS__
</div>
<main id="main" role="tabpanel" aria-labelledby="__FIRST_TAB__">
<div id="view-root" class="stack"></div>
</main>
</div>
<div id="toast" class="toast" role="status" aria-live="polite"></div>
<script>
__SCRIPT__
</script>
</body>
</html>
"""


def _style_css(spec: ToolSpec) -> str:
    css = _STYLE_CSS
    css = css.replace("__FONT_FAMILY__", _text(spec.fonts[0]))
    css = css.replace("__LIGHT__", _css_declarations(spec.tokens.light))
    css = css.replace("__DARK__", _css_declarations(spec.tokens.dark, indent="    "))
    return css


def _tabs_html(spec: ToolSpec) -> str:
    rows = []
    for index, tab in enumerate(spec.tabs):
        selected = "true" if index == 0 else "false"
        rows.append(
            f'<button type="button" class="tab" role="tab" id="tab-{tab.id}" '
            f'data-tab="{tab.id}" aria-selected="{selected}" aria-controls="view-root">{_esc_html(tab.label)}</button>'
        )
    return "\n".join(rows)


def _script(spec: ToolSpec, data_json: str) -> str:
    features = {flag: flag in spec.features for flag in FEATURE_FLAGS}
    view_kinds = {tab.id: tab.kind for tab in spec.tabs}
    state = (
        _STATE_JS.replace("__STORE_KEY__", spec.store_key)
        .replace("__FEATURES__", _json_literal(features))
        .replace("__VIEW_KINDS__", _json_literal(view_kinds))
    )
    parts = [
        _DATA_JS.replace("__DATA__", data_json),
        state,
        _ENGINE_JS,
        _VIEWS_JS,
        _EVENTS_JS,
        _INIT_JS,
    ]
    return "\n\n".join(parts)


def _string_leaves(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _string_leaves(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _string_leaves(item)


def assert_no_content_in_code(data: Any, code_segments: Sequence[str]) -> None:
    """Refuse to emit a tool whose code carries a literal piece of the content."""
    haystack = "\n".join(code_segments)
    for leaf in _string_leaves(data):
        text = leaf.strip()
        if len(text) < MIN_CONTENT_LEN:
            continue
        if text in haystack:
            raise ToolSpecError(
                f"content leaked into the generated code: {text!r} ({len(text)} chars) "
                "appears verbatim in the emitted markup/ENGINE/VIEWS/EVENTS; "
                "the tool must read it from the DATA block only"
            )


def render_single_file_tool(spec: ToolSpec, data: Mapping[str, Any]) -> str:
    """Render the complete single-file tool for ``spec`` and ``data``."""
    if not isinstance(spec, ToolSpec):
        raise ToolSpecError("render_single_file_tool expects a ToolSpec")
    if not isinstance(data, Mapping):
        raise ToolSpecError("data must be a mapping with programs and sessions")
    data_json = _json_literal(data).replace("</", "<\\/")
    script = _script(spec, data_json)
    html = _DOC
    html = html.replace("__TITLE__", _esc_html(spec.name))
    html = html.replace("__GENERATOR__", _esc_html(f"{AUTHORED_BY} single_file_tool"))
    html = html.replace("__FONT_QUERY__", _esc_html(spec.fonts[2]).replace("&amp;", "&"))
    html = html.replace("__STYLE__", _style_css(spec))
    html = html.replace("__TABS__", _tabs_html(spec))
    html = html.replace("__FIRST_TAB__", f"tab-{spec.tabs[0].id}")
    html = html.replace("__SCRIPT__", script)
    code_without_data = html.replace(data_json, "")
    assert_no_content_in_code(data, [code_without_data])
    return html


# ---------------------------------------------------------------------------
# lint
# ---------------------------------------------------------------------------


def _line_of(text: str, index: int) -> int:
    if index < 0:
        return 1
    return text.count("\n", 0, index) + 1


def _style_text(html: str) -> str:
    match = re.search(r"<style[^>]*>(.*?)</style>", html, re.S)
    return match.group(1) if match else ""


def _script_text(html: str) -> str:
    match = re.search(r"<script[^>]*>(.*?)</script>", html, re.S)
    return match.group(1) if match else ""


def _markup_text(html: str) -> str:
    start = html.find("</style>")
    end = html.find("<script")
    if start < 0 or end < 0 or end <= start:
        return ""
    return html[start + len("</style>") : end]


def _data_literal(script: str) -> tuple[Any, str]:
    marker = "const DATA = "
    start = script.find(marker)
    if start < 0:
        return None, ""
    pos = start + len(marker)
    try:
        value, end = json.JSONDecoder().raw_decode(script[pos:])
    except ValueError:
        return None, ""
    return value, script[pos : pos + end]


def _strip_brace_block(text: str, open_index: int) -> str:
    depth = 0
    index = open_index
    while index < len(text):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[:open_index] + text[index + 1 :]
        index += 1
    return text


def _strip_token_blocks(style: str) -> str:
    text = style
    for pattern in (
        r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{",
        r':root\[data-theme="dark"\]\s*\{',
        r":root\s*\{",
    ):
        match = re.search(pattern, text)
        while match:
            text = _strip_brace_block(text, match.end() - 1)
            match = re.search(pattern, text)
    return text


def _try_spans(script: str) -> list[tuple[int, int]]:
    spans = []
    for match in re.finditer(r"\btry\s*\{", script):
        open_index = match.end() - 1
        depth = 0
        index = open_index
        while index < len(script):
            char = script[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    break
            index += 1
        spans.append((open_index, index))
    return spans


_COLOUR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|\bhsla?\s*\(")
_CONTROL_RE = re.compile(r"<(input|textarea|select)\b[^>]*>", re.I)
_EXTERNAL_RE = re.compile(r'(?:src|href)\s*=\s*"([^"]*)"', re.I)
_ALLOWED_HOSTS = ("https://fonts.googleapis.com", "https://fonts.gstatic.com")


def _check_single_script(html: str) -> Finding | None:
    opens = len(re.findall(r"<script\b", html))
    closes = html.count("</script>")
    if opens == 1 and closes == 1:
        return None
    return Finding(
        _line_of(html, html.find("<script")),
        f"ONE .html file must carry exactly one script: found {opens} <script> and {closes} </script>",
    )


def _check_document_order(html: str) -> Finding | None:
    title = html.find("<title>")
    viewport = html.find('<meta name="claude:viewport-fit-sides"')
    font = re.search(r'<link\b[^>]*href="https://fonts\.googleapis\.com[^"]*"', html)
    style = html.find("<style")
    script = html.find("<script")
    font_index = font.start() if font else -1
    marks = [
        ("<title>", title),
        ('<meta name="claude:viewport-fit-sides">', viewport),
        ("google fonts <link>", font_index),
        ("<style>", style),
        ("<script>", script),
    ]
    for name, index in marks:
        if index < 0:
            return Finding(1, f"fixed file order: {name} is missing")
    for (name_a, index_a), (name_b, index_b) in zip(marks, marks[1:]):
        if index_a > index_b:
            return Finding(
                _line_of(html, index_b),
                f"fixed file order: {name_a} must come before {name_b}",
            )
    links = re.findall(r"<link\b[^>]*>", html)
    if len(links) != 1:
        return Finding(
            _line_of(html, links[1] if len(links) > 1 else 1),
            f"fixed file order: exactly one Google Fonts <link> is allowed, found {len(links)}",
        )
    script_text = _script_text(html)
    order = ["/* DATA */", "/* STATE */", "/* ENGINE */", "/* VIEWS */", "/* EVENTS */", "/* INIT */"]
    positions = [script_text.find(marker) for marker in order]
    for marker, position in zip(order, positions):
        if position < 0:
            return Finding(
                _line_of(html, max(script, 0)),
                f"script order: section marker {marker} is missing",
            )
    pairs = list(zip(order, positions))
    for (marker_a, pos_a), (marker_b, pos_b) in zip(pairs, pairs[1:]):
        if pos_a > pos_b:
            return Finding(
                _line_of(html, script + pos_b),
                f"script order: {marker_a} must come before {marker_b}",
            )
    return None


def _check_tokens(html: str) -> Finding | None:
    style = _style_text(html)
    if not style.strip():
        return Finding(1, "tokens: the document has no <style> block")
    light = re.search(r":root\s*\{([^}]*)\}", style)
    if not light or "--" not in light.group(1):
        return Finding(1, "tokens: :root must hold the light token values")
    if "@media (prefers-color-scheme: dark)" not in style:
        return Finding(1, "tokens: missing @media (prefers-color-scheme: dark)")
    media = re.search(r':root:not\(\[data-theme="light"\]\)\s*\{([^}]*)\}', style)
    explicit = re.search(r':root\[data-theme="dark"\]\s*\{([^}]*)\}', style)
    if not media:
        return Finding(1, 'tokens: missing :root:not([data-theme="light"]) dark block')
    if not explicit:
        return Finding(1, 'tokens: missing :root[data-theme="dark"] block')
    scheme_declarations = re.findall(r"(?<!prefers-)color-scheme:\s*dark", style)
    if len(scheme_declarations) != 2:
        return Finding(
            _line_of(html, html.find("color-scheme:")),
            f"tokens: color-scheme: dark must be declared twice (media + explicit), found {len(scheme_declarations)}",
        )
    media_vars = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", media.group(1)))
    explicit_vars = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", explicit.group(1)))
    if not media_vars:
        return Finding(1, "tokens: the dark media block declares no token values")
    if media_vars != explicit_vars:
        return Finding(1, "tokens: the two dark blocks must carry the same dark values")
    body = re.search(r"(?:^|\n)body\s*\{([^}]*)\}", style)
    if not body or "background:var(--" not in body.group(1).replace(" ", ""):
        return Finding(1, "tokens: body must set background from a token")
    if "color:var(--" not in body.group(1).replace(" ", ""):
        return Finding(1, "tokens: body must set color from a token")
    literal = _COLOUR_RE.search(
        _strip_token_blocks(style) + _markup_text(html) + _script_text(html).replace(_data_literal(_script_text(html))[1], "")
    )
    if literal:
        return Finding(
            _line_of(html, html.find(literal.group(0))),
            f"tokens: literal colour {literal.group(0)!r} appears outside the token blocks",
        )
    return None


def _check_layout(html: str) -> Finding | None:
    style = _style_text(html)
    required = (
        ("sticky program bar with env(safe-area-inset-top,0px)", r"\.program-bar\s*\{[^}]*position:\s*sticky"),
        ("env(safe-area-inset-top,0px) on the bar", r"\.program-bar\s*\{[^}]*env\(safe-area-inset-top,0px\)"),
        ("body::before paints the inset band", r"body::before\s*\{[^}]*env\(safe-area-inset-top,0px\)"),
        ("left gutter max(16px, env(safe-area-inset-left,0px))", r"padding-left:\s*max\(16px,\s*env\(safe-area-inset-left,0px\)\)"),
        ("right gutter max(16px, env(safe-area-inset-right,0px))", r"padding-right:\s*max\(16px,\s*env\(safe-area-inset-right,0px\)\)"),
        ("main max-width: 760px", r"main\s*\{[^}]*max-width:\s*760px"),
        ("min-width: 0 on flex/grid children", r"min-width:\s*0"),
        (".wrap{overflow-x:auto}", r"\.wrap\s*\{\s*overflow-x:\s*auto"),
        ("a 400px breakpoint", r"@media\s*\(max-width:\s*400px\)"),
    )
    for label, pattern in required:
        if not re.search(pattern, style):
            return Finding(1, f"layout: missing {label}")
    markup = _markup_text(html)
    if 'role="tablist"' not in markup:
        return Finding(1, 'layout: the tab strip needs role="tablist"')
    if "aria-selected" not in markup:
        return Finding(1, "layout: tabs need aria-selected")
    if 'class="wrap"' not in _script_text(html):
        return Finding(1, "layout: tables must sit inside .wrap{overflow-x:auto}")
    return None


def _check_persistence(html: str) -> Finding | None:
    script = _script_text(html)
    keys = re.findall(r'const\s+STORE_KEY\s*=\s*"([^"]+)"', script)
    if not keys:
        return Finding(1, "persistence: no STORE_KEY constant; exactly one versioned key is required")
    if not re.search(r"\.v\d+$", keys[0]):
        return Finding(1, f"persistence: storage key {keys[0]!r} is not versioned (.v1)")
    spans = _try_spans(script)
    for match in re.finditer(r"localStorage\b", script):
        if not any(start <= match.start() <= end for start, end in spans):
            return Finding(
                _line_of(html, html.find(_script_text(html)) + match.start()),
                "persistence: every localStorage access must sit inside try/catch",
            )
    for match in re.finditer(r"localStorage\.(getItem|setItem|removeItem)\s*\(\s*([^,)]*)", script):
        if "STORE_KEY" not in match.group(2):
            return Finding(
                _line_of(html, html.find(_script_text(html)) + match.start()),
                "persistence: exactly one storage key is allowed; found a second key",
            )
    if "if (!raw)" not in script:
        return Finding(1, "persistence: an empty store must render (loadState has no empty guard)")
    return None


def _check_copy(html: str) -> Finding | None:
    script = _script_text(html)
    call = script.find("navigator.clipboard.writeText")
    if call < 0:
        return Finding(1, "copy: navigator.clipboard.writeText is never called")
    catch = script.find(".catch(", call)
    if catch < 0:
        return Finding(
            _line_of(html, html.find(_script_text(html)) + call),
            "copy: the clipboard promise needs a .catch fallback",
        )
    if 'execCommand("copy")' not in script:
        return Finding(1, 'copy: the .catch path must fall back to execCommand("copy")')
    if "toast(" not in script:
        return Finding(1, "copy: a toast must confirm the copy")
    return None


def _check_dictation(html: str) -> Finding | None:
    script = _script_text(html)
    required = (
        ("window.SpeechRecognition || window.webkitSpeechRecognition", "dictation: use SpeechRecognition || webkitSpeechRecognition"),
        ("continuous = true", "dictation: continuous = true"),
        ("isFinal", "dictation: append final results only"),
        ('dispatchEvent(new Event("input"', "dictation: dispatch an input event so state saves"),
        ("onerror", "dictation: onerror must hide the button with a toast"),
        ("hidden = true", "dictation: onerror must hide the button"),
    )
    for needle, label in required:
        if needle not in script:
            return Finding(1, label)
    if "hidden = !speechEngine()" not in script:
        return Finding(1, "dictation: the button must stay hidden until the API is supported")
    return None


def _check_export(html: str) -> Finding | None:
    script = _script_text(html)
    if 'location.protocol === "file:"' not in script:
        return Finding(1, 'export: downloads must be guarded by location.protocol === "file:"')
    download = script.find("download=")
    if download >= 0:
        guard = script.find('location.protocol === "file:"')
        if guard > download:
            return Finding(1, "export: the file:// guard must precede the download links")
    if "FileReader" not in script or "readAsText" not in script:
        return Finding(1, "export: restore from <input type=file> must go through FileReader")
    if 'type="file"' not in script:
        return Finding(1, "export: restore needs an <input type=file>")
    if 'data-action="copy-markdown"' not in script or 'data-action="copy-json"' not in script:
        return Finding(1, "export: copy-as-Markdown and copy-as-JSON must always be available")
    if "restore-input" not in script:
        return Finding(1, "export: restore needs a paste box")
    return None


def _check_destructive(html: str) -> Finding | None:
    script = _script_text(html)
    if "Tap again to confirm" not in script:
        return Finding(1, "destructive: the confirm tap must relabel the button")
    for needle in ("alert(", "confirm(", "prompt("):
        index = script.find(needle)
        if index >= 0:
            return Finding(
                _line_of(html, html.find(_script_text(html)) + index),
                f"destructive: {needle} is banned in the tool",
            )
    return None


def _check_controls(html: str) -> Finding | None:
    document = html
    for match in _CONTROL_RE.finditer(document):
        if not re.search(r'\bid\s*=\s*"', match.group(0)):
            return Finding(_line_of(html, match.start()), "controls: every form control needs a stable id")
    markup = _markup_text(html)
    ids = re.findall(r'\bid\s*=\s*"([^"]+)"', markup)
    duplicates = sorted({value for value in ids if ids.count(value) > 1})
    if duplicates:
        return Finding(1, f"controls: duplicate id in the markup: {duplicates[0]}")
    style = _style_text(html)
    if not re.search(r"button:focus-visible[^{]*\{[^}]*outline", style):
        return Finding(1, "controls: buttons need a :focus-visible outline")
    if not re.search(r"\.tab:focus-visible[^{]*\{[^}]*outline", style):
        return Finding(1, "controls: tabs need a :focus-visible outline")
    if "prefers-reduced-motion" not in style:
        return Finding(1, "controls: prefers-reduced-motion must be respected")
    return None


def _check_containment(html: str) -> Finding | None:
    for match in _EXTERNAL_RE.finditer(html):
        url = match.group(1).strip()
        if not url or url.startswith("#") or url.startswith("data:"):
            continue
        if url.startswith(("http://", "https://")):
            if not url.startswith(_ALLOWED_HOSTS):
                return Finding(
                    _line_of(html, match.start()),
                    f"containment: external host not allowed: {url}",
                )
            continue
        if url.startswith("//"):
            return Finding(_line_of(html, match.start()), f"containment: protocol-relative url not allowed: {url}")
    script = _script_text(html)
    if re.search(r"\bfetch\s*\(", script):
        return Finding(1, "containment: fetch( is banned")
    if re.search(r"<iframe\b", html, re.I):
        return Finding(_line_of(html, html.lower().find("<iframe")), "containment: <iframe> is banned")
    return None


def _check_data_block(html: str) -> Finding | None:
    script = _script_text(html)
    data, literal = _data_literal(script)
    if data is None:
        return Finding(1, "content: the script needs one `const DATA = {...};` block generated at build time")
    if not isinstance(data, Mapping) or "programs" not in data:
        return Finding(1, "content: the DATA block must carry the generated content payload")
    rest = script.replace(literal, "")
    for leaf in _string_leaves(data):
        text = leaf.strip()
        if len(text) < MIN_CONTENT_LEN:
            continue
        if text in rest:
            return Finding(
                _line_of(html, html.find(text)),
                f"content: {text!r} appears outside the DATA block; content never lives in code",
            )
    return None


_CHECKS = (
    _check_single_script,
    _check_document_order,
    _check_tokens,
    _check_layout,
    _check_persistence,
    _check_copy,
    _check_dictation,
    _check_export,
    _check_destructive,
    _check_controls,
    _check_containment,
    _check_data_block,
)


def lint_single_file_tool(html: str) -> list[Finding]:
    """Return one Finding per failing contract line; an empty list is green."""
    findings = []
    for check in _CHECKS:
        finding = check(html)
        if finding is not None:
            findings.append(finding)
    return findings


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.factory.build.single_file_tool",
        description="Render or lint a single-file education tool.",
    )
    parser.add_argument("--spec", help="ToolSpec JSON path")
    parser.add_argument("--data", help="directory of Track.v1 *.yaml packs")
    parser.add_argument("--out", help="output .html path")
    parser.add_argument("--lint", dest="lint_path", help="lint an existing .html file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.lint_path:
        path = Path(args.lint_path)
        findings = lint_single_file_tool(path.read_text(encoding="utf-8"))
        for finding in findings:
            print(finding)
        if findings:
            print(f"{path}: {len(findings)} finding(s)")
            return 1
        print(f"{path}: 0 findings")
        return 0
    if not (args.spec and args.data and args.out):
        parser.error("--spec, --data and --out are required to generate (or use --lint)")
    spec = load_spec(args.spec)
    data = data_from_tracks(load_tracks(args.data))
    html = render_single_file_tool(spec, data)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    findings = lint_single_file_tool(html)
    for finding in findings:
        print(finding)
    if findings:
        print(f"{out}: {len(findings)} finding(s)")
        return 1
    print(f"{out}: wrote {len(html)} bytes, 0 findings, {len(data['programs'])} program(s), {len(data['sessions'])} session(s)")
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    sys.exit(main())
