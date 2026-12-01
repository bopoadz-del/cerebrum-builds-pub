"""Single-File Tool factory skill: generator and linter.

The skill contract lives in ``app/factory/standards/skills/single_file_tool.md``.
This module is its executable half:

* :func:`render_single_file_tool` turns a :class:`ToolSpec` plus content data
  into ONE self-contained HTML document (no build step, no server, no network).
* :func:`lint_single_file_tool` grades a finished document against every gate
  in that contract, returning ONE :class:`Finding` per failed gate.
* ``python -m app.factory.build.single_file_tool --spec ... --data ... --out ...``
  builds, writes and lints in one move.

Content never lives in code. The document body is ``const DATA = {...}``
rendered from YAML/JSON at build time; the engine, views and events are
content-free, and both the renderer (:class:`ToolSpecError`) and the linter
(``content.engine``) refuse a document where a data string of 12 or more
characters has leaked outside that block.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from html import escape as _escape_html
from pathlib import Path
from typing import Any, Iterator, Literal

__all__ = [
    "FEATURES",
    "FEATURE_ORDER",
    "Finding",
    "MIN_CONTENT_LEAK",
    "SECTION_ORDER",
    "TabSpec",
    "Tokens",
    "ToolSpec",
    "ToolSpecError",
    "build_document",
    "lint_single_file_tool",
    "load_data",
    "load_spec",
    "main",
    "render_single_file_tool",
    "spec_from_dict",
]

Feature = Literal["copy", "dictation", "export", "restore", "two_tap_clear"]

#: Features a spec may declare. Absent features drop their markup and wiring.
FEATURE_ORDER: tuple[str, ...] = (
    "copy",
    "dictation",
    "export",
    "restore",
    "two_tap_clear",
)
FEATURES: frozenset[str] = frozenset(FEATURE_ORDER)

#: A data string at or above this length is content and must not appear in code.
MIN_CONTENT_LEAK = 12

#: Script section banners, in the order the contract fixes them.
SECTION_ORDER: tuple[str, ...] = ("DATA", "STATE", "ENGINE", "VIEWS", "EVENTS", "INIT")

FONT_HOSTS: frozenset[str] = frozenset({"fonts.googleapis.com", "fonts.gstatic.com"})

_VERSIONED_KEY = re.compile(r"[._-]v\d+$")
_SLUG = re.compile(r"^[a-z][a-z0-9-]*$")
_TOKEN_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")

DEFAULT_LIGHT: dict[str, str] = {
    "bg": "#f7f6f2",
    "surface": "#ffffff",
    "ink": "#1d1c1a",
    "muted": "#5c5852",
    "line": "#ded9d0",
    "bar": "#ffffff",
    "bar-ink": "#1d1c1a",
    "accent": "#7a3f00",
    "accent-ink": "#ffffff",
    "focus": "#0b5fff",
    "danger": "#a3231b",
}
DEFAULT_DARK: dict[str, str] = {
    "bg": "#14140f",
    "surface": "#1e1e18",
    "ink": "#f2efe7",
    "muted": "#b3ada1",
    "line": "#3a382f",
    "bar": "#1e1e18",
    "bar-ink": "#f2efe7",
    "accent": "#ffcf7a",
    "accent-ink": "#241a00",
    "focus": "#8ab4ff",
    "danger": "#ff8a7a",
}


class ToolSpecError(ValueError):
    """A spec that cannot produce a contract-clean tool."""


@dataclass(frozen=True)
class Finding:
    """One failed contract gate."""

    code: str
    message: str

    @property
    def rule(self) -> str:
        """Alias kept because the contract calls these lines "rules"."""
        return self.code

    def __str__(self) -> str:  # pragma: no cover - formatting only
        return self.code + ": " + self.message


# ---------------------------------------------------------------------------
# Spec model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TabSpec:
    """One tab: a stable slug id, a human label, and its content-free view."""

    id: str
    label: str
    view: str

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _SLUG.match(self.id):
            raise ToolSpecError(
                "tab id must be a lowercase slug matching [a-z][a-z0-9-]*, got "
                + repr(self.id)
            )
        if not isinstance(self.label, str) or not self.label.strip():
            raise ToolSpecError("tab " + repr(self.id) + " needs a non-empty label")
        if not isinstance(self.view, str):
            raise ToolSpecError("tab " + repr(self.id) + " view must be a string")


@dataclass(frozen=True)
class Tokens:
    """Light and dark design tokens; both maps become CSS custom properties."""

    light: dict[str, str]
    dark: dict[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "light", _checked_tokens(self.light, "light"))
        object.__setattr__(self, "dark", _checked_tokens(self.dark, "dark"))


def _checked_tokens(mapping: Any, which: str) -> dict[str, str]:
    if not isinstance(mapping, dict):
        raise ToolSpecError("tokens." + which + " must be a dict of name -> value")
    out: dict[str, str] = {}
    for key, value in mapping.items():
        if not isinstance(key, str) or not _TOKEN_NAME.match(key):
            raise ToolSpecError(
                "tokens." + which + " has a non-identifier name: " + repr(key)
            )
        out[key] = str(value)
    return out


@dataclass(frozen=True)
class ToolSpec:
    """Everything a single-file tool needs that is not content."""

    name: str
    tabs: list[TabSpec]
    storage_key: str
    fonts: tuple[str, str, str]
    tokens: Tokens
    features: set[Feature]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ToolSpecError("tool name must be non-empty")
        tabs = list(self.tabs)
        if not tabs:
            raise ToolSpecError("a tool needs at least one tab")
        for tab in tabs:
            if not isinstance(tab, TabSpec):
                raise ToolSpecError("tabs must be TabSpec instances")
        ids = [tab.id for tab in tabs]
        if len(set(ids)) != len(ids):
            raise ToolSpecError("tab ids must be unique, got " + repr(ids))
        if not isinstance(self.storage_key, str) or not _VERSIONED_KEY.search(
            self.storage_key
        ):
            raise ToolSpecError(
                "storage_key must be versioned (for example 'tool.v1'), got "
                + repr(self.storage_key)
            )
        fonts = tuple(self.fonts)
        if len(fonts) != 3 or not all(isinstance(part, str) for part in fonts):
            raise ToolSpecError(
                "fonts must be (heading family, body family, weights) strings"
            )
        if not fonts[0].strip() or not fonts[1].strip():
            raise ToolSpecError("fonts needs a heading and a body family")
        if not isinstance(self.tokens, Tokens):
            raise ToolSpecError("tokens must be a Tokens instance")
        features = set(self.features)
        unknown = features - FEATURES
        if unknown:
            raise ToolSpecError("unknown features: " + repr(sorted(unknown)))
        object.__setattr__(self, "tabs", tabs)
        object.__setattr__(self, "fonts", fonts)
        object.__setattr__(self, "features", features)

    def has(self, feature: str) -> bool:
        return feature in self.features


# ---------------------------------------------------------------------------
# Content-leak guard
# ---------------------------------------------------------------------------


def _string_leaves(value: Any) -> Iterator[str]:
    """Walk ``value`` recursively, yielding every string leaf."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _string_leaves(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _string_leaves(item)


def _assert_views_content_free(spec: ToolSpec, data: Any) -> None:
    leaves = [leaf for leaf in _string_leaves(data) if len(leaf) >= MIN_CONTENT_LEAK]
    if not leaves:
        return
    for tab in spec.tabs:
        for leaf in leaves:
            if leaf in tab.view:
                raise ToolSpecError(
                    "tab "
                    + repr(tab.id)
                    + " view embeds content "
                    + repr(leaf[:32])
                    + " ("
                    + str(len(leaf))
                    + " chars); content belongs in the data file, bound with "
                    "data-bind"
                )


# ---------------------------------------------------------------------------
# Rendering: CSS
# ---------------------------------------------------------------------------


def _merge_tokens(defaults: dict[str, str], overrides: dict[str, str]) -> dict[str, str]:
    merged = dict(defaults)
    merged.update(overrides)
    return merged


def _declarations(tokens: dict[str, str], indent: str) -> str:
    lines = []
    for key, value in tokens.items():
        name = key.lstrip("-").replace("_", "-")
        lines.append(indent + "--" + name + ": " + value + ";")
    return "\n".join(lines)


def _font_stack(family: str, generic: str) -> str:
    return '"' + family.replace('"', "").strip() + '", ' + generic


def _section(name: str) -> str:
    return "  /* ===== SECTION: " + name + " ===== */"


BASE_CSS = r"""
    *, *::before, *::after { box-sizing: border-box; }
    html { -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }
    body {
      margin: 0;
      min-height: 100vh;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--font-body);
      font-size: 16px;
      line-height: 1.5;
      overflow-x: hidden;
      -webkit-font-smoothing: antialiased;
    }
    body::before {
      content: "";
      position: fixed;
      top: 0;
      left: 0;
      right: 0;
      height: env(safe-area-inset-top, 0px);
      background: var(--bar);
      z-index: 50;
      pointer-events: none;
    }
    .bar {
      position: sticky;
      top: 0;
      z-index: 40;
      padding-top: env(safe-area-inset-top, 0px);
      padding-left: max(16px, env(safe-area-inset-left, 0px));
      padding-right: max(16px, env(safe-area-inset-right, 0px));
      padding-bottom: 6px;
      background: var(--bar);
      color: var(--bar-ink);
      border-bottom: 1px solid var(--line);
    }
    .title {
      margin: 8px 0 4px;
      font-family: var(--font-heading);
      font-size: 1.25rem;
      font-weight: 600;
      letter-spacing: -0.01em;
      min-width: 0;
      overflow-wrap: anywhere;
    }
    .tabs {
      display: flex;
      gap: 6px;
      overflow-x: auto;
      scrollbar-width: thin;
      padding: 2px 0 4px;
    }
    .tabs > [role="tab"] {
      flex: 0 0 auto;
      min-width: 0;
    }
    [role="tab"] {
      appearance: none;
      border: 1px solid var(--line);
      border-radius: 999px;
      background: var(--surface);
      color: var(--ink);
      font: inherit;
      font-size: 0.9375rem;
      padding: 6px 12px;
      cursor: pointer;
    }
    [role="tab"][aria-selected="true"] {
      background: var(--accent);
      border-color: var(--accent);
      color: var(--accent-ink);
    }
    main {
      max-width: 760px;
      margin: 0 auto;
      padding: 16px max(16px, env(safe-area-inset-right, 0px))
        max(24px, env(safe-area-inset-bottom, 0px))
        max(16px, env(safe-area-inset-left, 0px));
    }
    .panel[hidden], [hidden] { display: none !important; }
    .card {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 14px;
      margin: 0 0 14px;
      min-width: 0;
    }
    .card-title {
      margin: 0 0 8px;
      font-family: var(--font-heading);
      font-size: 1rem;
      font-weight: 600;
      min-width: 0;
    }
    .grid > *, .row > *, .stack > *, .panel, .field {
      min-width: 0;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 10px;
    }
    .row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 6px;
    }
    .stack { display: grid; gap: 10px; }
    p, li, h1, h2, h3, label, span {
      min-width: 0;
      overflow-wrap: anywhere;
    }
    .lede { margin: 0 0 10px; color: var(--muted); }
    button, input[type="file"] {
      font: inherit;
      border-radius: 10px;
      border: 1px solid var(--line);
      background: var(--surface);
      color: var(--ink);
      padding: 8px 12px;
      cursor: pointer;
      min-width: 0;
    }
    button[aria-pressed="true"] {
      background: var(--accent);
      border-color: var(--accent);
      color: var(--accent-ink);
    }
    button.danger { border-color: var(--danger); color: var(--danger); }
    textarea {
      width: 100%;
      font: inherit;
      color: var(--ink);
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 8px 10px;
      resize: vertical;
      min-width: 0;
    }
    :focus-visible {
      outline: 2px solid var(--focus);
      outline-offset: 2px;
    }
    .wrap {
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      margin: 0 0 10px;
    }
    .wrap table {
      border-collapse: collapse;
      width: 100%;
      max-width: 100%;
      font-size: 0.9375rem;
    }
    .wrap th, .wrap td {
      border-bottom: 1px solid var(--line);
      padding: 6px 8px;
      text-align: left;
      vertical-align: top;
    }
    .toast {
      position: fixed;
      left: 50%;
      transform: translateX(-50%);
      bottom: max(16px, env(safe-area-inset-bottom, 0px));
      max-width: min(100% - 32px, 420px);
      padding: 8px 14px;
      border-radius: 999px;
      background: var(--ink);
      color: var(--bg);
      font-size: 0.9375rem;
      box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25);
      opacity: 0;
      transition: opacity 140ms ease-out;
      pointer-events: none;
      z-index: 60;
    }
    .toast[data-visible="true"] { opacity: 1; }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        animation-duration: 0.001ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.001ms !important;
        scroll-behavior: auto !important;
      }
    }
    @media (max-width: 400px) {
      main { padding-left: max(16px, env(safe-area-inset-left, 0px)); }
      .title { font-size: 1.125rem; }
    }
"""


def _style_block(spec: ToolSpec) -> str:
    light = _merge_tokens(DEFAULT_LIGHT, spec.tokens.light)
    dark = _merge_tokens(DEFAULT_DARK, spec.tokens.dark)
    heading = _font_stack(spec.fonts[0], 'Georgia, "Iowan Old Style", serif')
    body = _font_stack(spec.fonts[1], 'system-ui, -apple-system, "Segoe UI", sans-serif')
    parts = [
        "  <style>",
        "    /* token block first: every rule below is painted from these */",
        "    :root {",
        "      color-scheme: light;",
        _declarations(light, "      "),
        "      --font-heading: " + heading + ";",
        "      --font-body: " + body + ";",
        "    }",
        "    @media (prefers-color-scheme: dark) {",
        "      :root {",
        "        color-scheme: dark;",
        _declarations(dark, "        "),
        "      }",
        "    }",
        '    :root[data-theme="dark"] {',
        "      color-scheme: dark;",
        _declarations(dark, "      "),
        "    }",
        '    :root[data-theme="light"] {',
        "      color-scheme: light;",
        _declarations(light, "      "),
        "    }",
        BASE_CSS.rstrip("\n"),
        "  </style>",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Rendering: markup
# ---------------------------------------------------------------------------


def _fonts_href(spec: ToolSpec) -> str:
    heading, body, weights = spec.fonts
    weight_clause = ""
    if weights.strip():
        weight_clause = ":wght@" + weights.strip()
    families = [
        "family=" + heading.strip().replace(" ", "+") + weight_clause,
        "family=" + body.strip().replace(" ", "+") + weight_clause,
    ]
    url = (
        "https://fonts.googleapis.com/css2?"
        + "&".join(families)
        + "&display=swap"
    )
    return _escape_html(url, quote=True)


_WRAP_TABLE = re.compile(r"(<table\b.*?</table>)", re.IGNORECASE | re.DOTALL)


def _wrap_tables(view: str) -> str:
    """Every table scrolls inside its own box, never the page."""
    if 'class="wrap"' in view:
        return view
    return _WRAP_TABLE.sub(lambda match: '<div class="wrap">' + match.group(1) + "</div>", view)


def _tabs_markup(spec: ToolSpec) -> str:
    lines = [
        '        <div class="tabs" id="tablist" role="tablist" aria-label="Sections">'
    ]
    for index, tab in enumerate(spec.tabs):
        selected = "true" if index == 0 else "false"
        roving = "0" if index == 0 else "-1"
        lines.append(
            '          <button type="button" role="tab" class="tab" id="tab-'
            + tab.id
            + '" data-tab="'
            + tab.id
            + '" aria-controls="panel-'
            + tab.id
            + '" aria-selected="'
            + selected
            + '" tabindex="'
            + roving
            + '">'
            + _escape_html(tab.label)
            + "</button>"
        )
    lines.append("        </div>")
    return "\n".join(lines)


def _panels_markup(spec: ToolSpec) -> str:
    chunks = []
    for index, tab in enumerate(spec.tabs):
        hidden = "" if index == 0 else " hidden"
        chunks.append(
            '        <section class="panel card" id="panel-'
            + tab.id
            + '" role="tabpanel" aria-labelledby="tab-'
            + tab.id
            + '" tabindex="0"'
            + hidden
            + ">"
        )
        chunks.append(_wrap_tables(tab.view).strip("\n"))
        chunks.append("        </section>")
    return "\n".join(chunks)


def _markup(spec: ToolSpec) -> str:
    parts = [
        '  <header class="bar" role="banner">',
        '        <h1 class="title" id="tool-title">' + _escape_html(spec.name) + "</h1>",
        _tabs_markup(spec),
        "  </header>",
        '  <main id="main">',
        _panels_markup(spec),
        '        <section class="card" id="actions-card" aria-labelledby="actions-title">',
        '          <h2 class="card-title" id="actions-title">Actions</h2>',
        '          <div class="row" id="action-row">',
        '            <button type="button" id="btn-copy-md">Copy as Markdown</button>',
        '            <button type="button" id="btn-copy-json">Copy as JSON</button>',
        '            <button type="button" id="btn-theme" aria-pressed="false">Toggle theme</button>',
        "          </div>",
    ]
    if spec.has("export"):
        parts.extend(
            [
                '          <div class="row" id="export-zone" hidden>',
                '            <button type="button" id="btn-export-md">Download .md</button>',
                '            <button type="button" id="btn-export-json">Download .json</button>',
                "          </div>",
            ]
        )
    if spec.has("two_tap_clear"):
        parts.extend(
            [
                '          <div class="row" id="clear-zone">',
                '            <button type="button" id="btn-clear" class="danger">Clear saved data</button>',
                "          </div>",
            ]
        )
    parts.append("        </section>")
    if spec.has("restore"):
        parts.extend(
            [
                '        <section class="card" id="restore-card" aria-labelledby="restore-title">',
                '          <h2 class="card-title" id="restore-title">Restore</h2>',
                '          <div class="stack">',
                '            <label for="restore-text">Paste saved JSON</label>',
                '            <textarea id="restore-text" rows="4" spellcheck="false"></textarea>',
                '            <div class="row">',
                '              <button type="button" id="btn-restore-paste">Restore from paste</button>',
                "            </div>",
                '            <label for="restore-file">Or choose a saved JSON file</label>',
                '            <input type="file" id="restore-file" accept=".json,application/json">',
                "          </div>",
                "        </section>",
            ]
        )
    if spec.has("dictation"):
        parts.extend(
            [
                '        <section class="card" id="dictation-card" aria-labelledby="dictation-title">',
                '          <h2 class="card-title" id="dictation-title">Dictation</h2>',
                '          <div class="stack">',
                '            <label for="dictation-text">Spoken notes</label>',
                '            <textarea id="dictation-text" data-field="notes" rows="4"></textarea>',
                '            <div class="row">',
                '              <button type="button" id="btn-dictate" aria-pressed="false" hidden>Start dictation</button>',
                "            </div>",
                "          </div>",
                "        </section>",
            ]
        )
    parts.extend(
        [
            "  </main>",
            '  <div class="toast" id="toast" role="status" aria-live="polite" data-visible="false"></div>',
        ]
    )
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Rendering: the single script
# ---------------------------------------------------------------------------

ENGINE_JS = r"""  /* ===== SECTION: ENGINE ===== */
  function getPath(root, path) {
    if (!path) { return ""; }
    var node = root;
    var parts = String(path).split(".");
    for (var i = 0; i < parts.length; i += 1) {
      if (node === null || node === undefined) { return ""; }
      node = node[parts[i]];
    }
    return node === null || node === undefined ? "" : node;
  }

  function textValue(node) {
    if (node === null || node === undefined) { return ""; }
    if (Array.isArray(node)) { return node.map(textValue).join(", "); }
    if (typeof node === "object") { return JSON.stringify(node); }
    return String(node);
  }

  function readStore() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) { return null; }
      var parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") { return parsed; }
      return null;
    } catch (err) {
      return null;
    }
  }

  function writeStore(text) {
    try {
      window.localStorage.setItem(STORAGE_KEY, String(text));
      return true;
    } catch (err) {
      return false;
    }
  }

  function clearStore() {
    try {
      window.localStorage.removeItem(STORAGE_KEY);
      return true;
    } catch (err) {
      return false;
    }
  }

  var toastTimer = 0;

  function toast(message) {
    var node = document.getElementById("toast");
    if (!node) { return; }
    node.textContent = String(message);
    node.setAttribute("data-visible", "true");
    if (toastTimer) { window.clearTimeout(toastTimer); }
    toastTimer = window.setTimeout(function () {
      node.setAttribute("data-visible", "false");
      toastTimer = 0;
    }, 2600);
  }

  function fallbackCopy(text, label) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "readonly");
    area.setAttribute("aria-hidden", "true");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    document.body.appendChild(area);
    area.select();
    var copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (err) {
      copied = false;
    }
    document.body.removeChild(area);
    toast(copied ? label + " copied" : "Copy blocked - select the text and copy it");
  }

  function copyText(text, label) {
    var body = String(text);
    function done() { toast(label + " copied"); }
    function failed() { fallbackCopy(body, label); }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(body).then(done).catch(failed);
      return;
    }
    fallbackCopy(body, label);
  }

  function snapshot() {
    return { theme: state.theme, activeTab: state.activeTab, values: state.values };
  }

  function persist() {
    return writeStore(JSON.stringify(snapshot()));
  }

  function serializeJson() {
    return JSON.stringify(snapshot(), null, 2);
  }

  function serializeMarkdown() {
    var lines = ["# " + document.title, ""];
    var keys = Object.keys(state.values).sort();
    var written = 0;
    for (var i = 0; i < keys.length; i += 1) {
      var key = keys[i];
      var value = state.values[key];
      if (value === undefined || value === null || String(value) === "") { continue; }
      lines.push("## " + key);
      lines.push("");
      lines.push(String(value));
      lines.push("");
      written += 1;
    }
    if (!written) { lines.push("_Nothing entered yet._"); }
    return lines.join("\n");
  }

  function downloadFile(fileName, text) {
    if (location.protocol === "file:") {
      var type = fileName.indexOf(".json") > 0
        ? "application/json"
        : "text/markdown";
      var blob = new Blob([String(text)], { type: type + ";charset=utf-8" });
      var url = URL.createObjectURL(blob);
      var link = document.createElement("a");
      link.setAttribute("download", fileName);
      link.href = url;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      toast("Saved " + fileName);
    } else {
      toast("Saving a file needs the tool opened from local storage");
    }
  }

  function bindClick(id, handler) {
    var node = document.getElementById(id);
    if (!node) { return; }
    node.addEventListener("click", handler);
  }

  function firstTabId() {
    var tab = document.querySelector("[role=tab]");
    return tab ? tab.getAttribute("data-tab") : "";
  }
"""

VIEWS_JS = r"""  /* ===== SECTION: VIEWS ===== */
  function renderBindings() {
    var nodes = document.querySelectorAll("[data-bind]");
    for (var i = 0; i < nodes.length; i += 1) {
      var node = nodes[i];
      var path = node.getAttribute("data-bind") || "";
      var value = textValue(getPath(DATA, path));
      if (node.hasAttribute("data-bind-attr")) {
        node.setAttribute(node.getAttribute("data-bind-attr"), value);
      } else {
        node.textContent = value;
      }
    }
  }

  function renderFields() {
    var nodes = document.querySelectorAll("[data-field]");
    for (var i = 0; i < nodes.length; i += 1) {
      var node = nodes[i];
      var key = node.getAttribute("data-field") || "";
      var stored = state.values[key];
      node.value = stored === undefined || stored === null ? "" : String(stored);
    }
  }

  function applyTheme() {
    var root = document.documentElement;
    if (state.theme === "dark" || state.theme === "light") {
      root.setAttribute("data-theme", state.theme);
    } else {
      root.removeAttribute("data-theme");
    }
  }

  function activateTab(tabId) {
    var wanted = tabId;
    var tabs = document.querySelectorAll("[role=tab]");
    var found = false;
    for (var i = 0; i < tabs.length; i += 1) {
      var tab = tabs[i];
      var match = tab.getAttribute("data-tab") === wanted;
      if (match) { found = true; }
      tab.setAttribute("aria-selected", match ? "true" : "false");
      tab.setAttribute("tabindex", match ? "0" : "-1");
      var panel = document.getElementById(tab.getAttribute("aria-controls"));
      if (!panel) { continue; }
      if (match) { panel.removeAttribute("hidden"); } else { panel.setAttribute("hidden", "hidden"); }
    }
    if (!found) {
      var first = firstTabId();
      if (first && first !== wanted) { return activateTab(first); }
    }
    state.activeTab = wanted;
    return found;
  }

  function renderExportAvailability() {
    var zone = document.getElementById("export-zone");
    if (!zone) { return; }
    if (location.protocol === "file:") {
      zone.removeAttribute("hidden");
    } else {
      zone.setAttribute("hidden", "hidden");
    }
  }
"""


def _events_js(spec: ToolSpec) -> str:
    parts = [
        r"""  /* ===== SECTION: EVENTS ===== */
  var pendingSave = 0;

  function saveSoon() {
    if (pendingSave) { window.clearTimeout(pendingSave); }
    pendingSave = window.setTimeout(function () {
      pendingSave = 0;
      persist();
    }, 200);
  }

  function fieldFor(target) {
    var node = target;
    while (node && node !== document.body) {
      if (node.getAttribute && node.getAttribute("data-field")) { return node; }
      node = node.parentNode;
    }
    return null;
  }

  function wireTabs() {
    var list = document.getElementById("tablist");
    if (!list) { return; }
    list.addEventListener("click", function (event) {
      var node = event.target;
      while (node && node !== list) {
        if (node.getAttribute && node.getAttribute("role") === "tab") {
          activateTab(node.getAttribute("data-tab"));
          persist();
          return;
        }
        node = node.parentNode;
      }
    });
    list.addEventListener("keydown", function (event) {
      var step = event.key === "ArrowRight" ? 1 : (event.key === "ArrowLeft" ? -1 : 0);
      if (!step) { return; }
      var tabs = list.querySelectorAll("[role=tab]");
      if (!tabs.length) { return; }
      var index = 0;
      for (var i = 0; i < tabs.length; i += 1) {
        if (tabs[i].getAttribute("aria-selected") === "true") { index = i; }
      }
      var next = tabs[(index + step + tabs.length) % tabs.length];
      next.focus();
      persist();
      event.preventDefault();
    });
  }

  function wireFields() {
    function absorb(event) {
      var field = fieldFor(event.target);
      if (!field) { return; }
      state.values[field.getAttribute("data-field")] = field.value;
      saveSoon();
    }
    document.addEventListener("input", absorb);
    document.addEventListener("change", absorb);
  }

  function wireCopy() {
    bindClick("btn-copy-md", function () { copyText(serializeMarkdown(), "Markdown"); });
    bindClick("btn-copy-json", function () { copyText(serializeJson(), "JSON"); });
  }

  function wireTheme() {
    bindClick("btn-theme", function () {
      var current = document.documentElement.getAttribute("data-theme");
      var prefers = window.matchMedia
        ? window.matchMedia("(prefers-color-scheme: dark)").matches
        : false;
      if (current === "dark") { state.theme = "light"; }
      else if (current === "light") { state.theme = "dark"; }
      else { state.theme = prefers ? "light" : "dark"; }
      applyTheme();
      persist();
      toast(state.theme === "dark" ? "Dark theme" : "Light theme");
    });
  }
"""
    ]
    if spec.has("export"):
        parts.append(
            r"""
  function wireExport() {
    if (location.protocol === "file:") {
      bindClick("btn-export-md", function () {
        downloadFile("tool-export.md", serializeMarkdown());
      });
      bindClick("btn-export-json", function () {
        downloadFile("tool-export.json", serializeJson());
      });
    }
  }
"""
        )
    if spec.has("restore"):
        parts.append(
            r"""
  function mergeRestored(text) {
    var parsed = null;
    try {
      parsed = JSON.parse(text);
    } catch (err) {
      parsed = null;
    }
    if (!parsed || typeof parsed !== "object") {
      toast("That does not look like saved JSON");
      return;
    }
    var source = parsed.values && typeof parsed.values === "object" ? parsed.values : parsed;
    var keys = Object.keys(source);
    for (var i = 0; i < keys.length; i += 1) {
      var value = source[keys[i]];
      if (value === null || value === undefined) { continue; }
      state.values[keys[i]] = typeof value === "string" ? value : textValue(value);
    }
    if (typeof parsed.theme === "string") { state.theme = parsed.theme; }
    if (typeof parsed.activeTab === "string") { state.activeTab = parsed.activeTab; }
    applyTheme();
    renderFields();
    activateTab(state.activeTab);
    persist();
    toast("Restored " + keys.length + (keys.length === 1 ? " field" : " fields"));
  }

  function wireRestore() {
    bindClick("btn-restore-paste", function () {
      var box = document.getElementById("restore-text");
      if (!box) { return; }
      var text = String(box.value || "").trim();
      if (!text) { toast("Paste saved JSON first"); return; }
      mergeRestored(text);
    });
    var picker = document.getElementById("restore-file");
    if (!picker) { return; }
    picker.addEventListener("change", function () {
      var choice = picker.files && picker.files[0];
      if (!choice) { return; }
      var reader = new FileReader();
      reader.onload = function () { mergeRestored(String(reader.result || "")); };
      reader.onerror = function () { toast("Could not read that file"); };
      reader.readAsText(choice);
    });
  }
"""
        )
    if spec.has("two_tap_clear"):
        parts.append(
            r"""
  var clearArmed = false;
  var clearTimer = 0;

  function disarmClear() {
    clearArmed = false;
    if (clearTimer) { window.clearTimeout(clearTimer); clearTimer = 0; }
    var button = document.getElementById("btn-clear");
    if (button) { button.textContent = "Clear saved data"; }
  }

  function wireClear() {
    var button = document.getElementById("btn-clear");
    if (!button) { return; }
    button.addEventListener("click", function () {
      if (!clearArmed) {
        clearArmed = true;
        button.textContent = "Tap again to confirm";
        clearTimer = window.setTimeout(disarmClear, 4000);
        return;
      }
      clearArmed = false;
      if (clearTimer) { window.clearTimeout(clearTimer); clearTimer = 0; }
      state.values = {};
      state.theme = "";
      clearStore();
      applyTheme();
      renderFields();
      activateTab(firstTabId());
      button.textContent = "Clear saved data";
      toast("Saved data cleared");
    });
  }
"""
        )
    if spec.has("dictation"):
        parts.append(
            r"""
  function dictationTarget() {
    return document.getElementById("dictation-text");
  }

  function setupDictation() {
    var button = document.getElementById("btn-dictate");
    if (!button) { return; }
    var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) { button.hidden = true; return; }
    button.hidden = false;
    var active = null;

    function stop() {
      if (!active) { return; }
      active.stop();
      active = null;
      button.setAttribute("aria-pressed", "false");
      button.textContent = "Start dictation";
    }

    function append(text) {
      var field = dictationTarget();
      if (!field) { return; }
      var clean = String(text).replace(/\s+/g, " ").trim();
      if (!clean) { return; }
      var prior = String(field.value || "").replace(/\s+$/, "");
      field.value = prior ? prior + " " + clean : clean;
      field.dispatchEvent(new Event("input", { bubbles: true }));
    }

    button.addEventListener("click", function () {
      if (active) { stop(); return; }
      var recognizer = new Recognition();
      recognizer.continuous = true;
      recognizer.interimResults = true;
      recognizer.lang = document.documentElement.getAttribute("lang") || "en";
      recognizer.onresult = function (event) {
        var finalText = "";
        for (var i = event.resultIndex; i < event.results.length; i += 1) {
          if (event.results[i].isFinal) { finalText += event.results[i][0].transcript; }
        }
        append(finalText);
      };
      recognizer.onerror = function () {
        button.hidden = true;
        stop();
        toast("Dictation is unavailable on this device");
      };
      recognizer.onend = function () { stop(); };
      try {
        recognizer.start();
        active = recognizer;
        button.setAttribute("aria-pressed", "true");
        button.textContent = "Stop dictation";
        toast("Listening");
      } catch (err) {
        button.hidden = true;
        toast("Dictation is unavailable on this device");
      }
    });
  }
"""
        )
    parts.append(_init_js(spec))
    return "".join(parts)


def _init_js(spec: ToolSpec) -> str:
    calls = [
        "    applyTheme();",
        "    renderBindings();",
        "    renderFields();",
        "    activateTab(state.activeTab);",
        "    renderExportAvailability();",
        "    wireTabs();",
        "    wireFields();",
        "    wireCopy();",
        "    wireTheme();",
    ]
    if spec.has("export"):
        calls.append("    wireExport();")
    if spec.has("restore"):
        calls.append("    wireRestore();")
    if spec.has("two_tap_clear"):
        calls.append("    wireClear();")
    if spec.has("dictation"):
        calls.append("    setupDictation();")
    body = "\n".join(
        [
            r"""
  function init() {
    var saved = readStore();
    if (saved) {
      if (saved.values && typeof saved.values === "object") { state.values = saved.values; }
      if (typeof saved.theme === "string") { state.theme = saved.theme; }
      if (typeof saved.activeTab === "string") { state.activeTab = saved.activeTab; }
    }
"""
        ]
        + calls
        + [
            "  }",
            "",
            _section("INIT"),
            "  init();",
            "",
        ]
    )
    return body


def _script(spec: ToolSpec, payload: str) -> str:
    lines = [
        "  <script>",
        _section("DATA"),
        "  const DATA = " + payload + ";",
        "",
        _section("STATE"),
        "  const STORAGE_KEY = " + json.dumps(spec.storage_key) + ";",
        '  const state = { activeTab: '
        + json.dumps(spec.tabs[0].id)
        + ', theme: "", values: {} };',
        "",
        ENGINE_JS.rstrip("\n"),
        "",
        VIEWS_JS.rstrip("\n"),
        "",
        _events_js(spec).rstrip("\n"),
        "  </script>",
    ]
    return "\n".join(lines)


def _data_payload(data: Any) -> str:
    try:
        payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ToolSpecError("data must be JSON serialisable: " + str(exc)) from exc
    # A "</script>" inside content would close the document's only script tag.
    payload = payload.replace("</", "<\\/")
    return payload.replace("\n", "\n  ")


# ---------------------------------------------------------------------------
# Public renderer
# ---------------------------------------------------------------------------


def render_single_file_tool(spec: ToolSpec, data: Any) -> str:
    """Render ``spec`` and ``data`` into one self-contained HTML document."""
    if not isinstance(spec, ToolSpec):
        raise ToolSpecError("spec must be a ToolSpec")
    _assert_views_content_free(spec, data)
    payload = _data_payload(data)
    feature_list = " ".join(name for name in FEATURE_ORDER if spec.has(name))
    head = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "  <head>",
        '  <meta charset="utf-8">',
        '  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
        "  <title>" + _escape_html(spec.name) + "</title>",
        '  <meta name="claude:viewport-fit-sides" content="cover">',
        '  <meta name="claude:features" content="' + _escape_html(feature_list, quote=True) + '">',
        '  <link rel="stylesheet" href="' + _fonts_href(spec) + '">',
        _style_block(spec),
        "  </head>",
    ]
    return "\n".join(
        head + ["  <body>", _markup(spec), _script(spec, payload), "  </body>", "</html>", ""]
    )


#: Alias kept for readers who expect the build verb.
build_document = render_single_file_tool


# ---------------------------------------------------------------------------
# Linting
# ---------------------------------------------------------------------------

_TAG_WITH_ATTR = re.compile(
    r"<(?:button|input|textarea|select|a)\b[^>]*>", re.IGNORECASE
)
_EXTERNAL_REF = re.compile(
    r"""(?:src|href)\s*=\s*["']([^"']*)["']""", re.IGNORECASE
)
_URL_WITH_HOST = re.compile(r"^(?:https?:)?//([^/?#\"']+)", re.IGNORECASE)


def _compact(text: str) -> str:
    """Whitespace-free lowercase form, for order- and spacing-insensitive CSS checks."""
    return re.sub(r"\s+", "", text).lower()


def _blank_out(text: str, pattern: str) -> str:
    """Replace matches with spaces so offsets survive; used to ignore declarations."""
    return re.sub(pattern, lambda match: " " * len(match.group(0)), text)


def _match_brace(text: str, open_index: int) -> int:
    """Index of the ``}`` that closes the ``{`` at ``open_index``.

    String, template-string, line-comment and block-comment spans are skipped so
    a brace inside a literal does not unbalance the scan.
    """
    depth = 0
    index = open_index
    length = len(text)
    quote_ctx = ""
    while index < length:
        char = text[index]
        if quote_ctx:
            if char == "\\":
                index += 2
                continue
            if char == quote_ctx:
                quote_ctx = ""
            index += 1
            continue
        if char in "\"'`":
            quote_ctx = char
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            end = text.find("*/", index + 2)
            index = length if end < 0 else end + 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return length - 1


def _compact_block(text: str, open_index: int) -> int:
    """Index of the ``}`` closing ``{`` at ``open_index`` in whitespace-stripped CSS."""
    depth = 0
    for index in range(open_index, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return len(text) - 1


def _spans_after(text: str, pattern: str) -> list[tuple[int, int]]:
    """Brace-matched blocks opened by every match of ``pattern``."""
    spans: list[tuple[int, int]] = []
    for match in re.finditer(pattern, text):
        brace = text.find("{", match.end() - 1)
        if brace < 0:
            continue
        spans.append((match.start(), _match_brace(text, brace)))
    return spans


def _inside(spans: list[tuple[int, int]], position: int) -> bool:
    return any(start <= position <= end for start, end in spans)


def _script_body(html: str) -> str:
    match = re.search(r"<script\b[^>]*>", html, re.IGNORECASE)
    if not match:
        return ""
    end = html.lower().find("</script>", match.end())
    if end < 0:
        return html[match.end():]
    return html[match.end():end]


def _declared_features(html: str) -> set[str]:
    match = re.search(
        r"""<meta\s+name=["']claude:features["']\s+content=["']([^"']*)["']""",
        html,
        re.IGNORECASE,
    )
    if not match:
        return set(FEATURE_ORDER)
    return {part for part in match.group(1).split() if part}


def _data_block_span(html: str) -> tuple[int, int, str] | None:
    """Locate ``const DATA = {...};`` and return (start, end, raw json)."""
    match = re.search(r"const\s+DATA\s*=\s*", html)
    if not match:
        return None
    index = match.end()
    length = len(html)
    depth = 0
    quote_ctx = ""
    while index < length:
        char = html[index]
        if quote_ctx:
            if char == "\\":
                index += 2
                continue
            if char == quote_ctx:
                quote_ctx = ""
            index += 1
            continue
        if char in "\"'":
            quote_ctx = char
            index += 1
            continue
        if char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
            if depth == 0:
                end = index + 1
                return match.start(), end, html[match.end():end]
        index += 1
    return None


def _localstorage_outside_try(script: str) -> list[int]:
    spans = _spans_after(_blank_out(script, r"/\*.*?\*/"), r"\btry\s*\{")
    return [
        match.start()
        for match in re.finditer(r"localStorage", script)
        if not _inside(spans, match.start())
    ]


def _hosts(html: str) -> list[str]:
    found = []
    for match in _EXTERNAL_REF.finditer(html):
        host = _URL_WITH_HOST.match(match.group(1).strip())
        if host:
            found.append(host.group(1).lower())
    return found


def _statement_end(text: str, start: int) -> int:
    depth = 0
    index = start
    length = len(text)
    while index < length:
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char in ";}" and depth <= 0:
            return index + 1
        index += 1
    return length


def lint_single_file_tool(html: str) -> list[Finding]:
    """Grade ``html`` against the single-file tool contract.

    Exactly one :class:`Finding` per failed gate; an empty list means the
    document passes every gate.
    """
    if not isinstance(html, str) or not html.strip():
        return [Finding("file.self_contained", "the document is empty")]

    findings: list[Finding] = []
    compact = _compact(html)
    script = _script_body(html)
    declared = _declared_features(html)

    # --- delivery shape -------------------------------------------------
    if re.search(r"<script\b[^>]*\bsrc\s*=", html, re.IGNORECASE):
        findings.append(
            Finding(
                "file.self_contained",
                "the document loads an external script; it must open from a phone "
                "file browser with no build step and no server",
            )
        )
    elif re.search(r"""<script\b[^>]*type=["']module["']""", html, re.IGNORECASE):
        findings.append(
            Finding(
                "file.self_contained",
                'a type="module" script is blocked on file:// by CORS; use a classic script',
            )
        )
    elif re.search(r"""<link\b[^>]*rel=["']stylesheet["'][^>]*href=["'](?!https://fonts\.)""", html, re.IGNORECASE):
        findings.append(
            Finding(
                "file.self_contained",
                "an external stylesheet is linked; all CSS belongs in the single "
                "inline <style>",
            )
        )

    title_at = html.lower().find("<title")
    style_at = html.lower().find("<style")
    script_at = html.lower().find("<script")
    body_at = html.lower().find("<body")
    meta_sides_at = html.lower().find('name="claude:viewport-fit-sides"')
    if (
        title_at < 0
        or meta_sides_at < 0
        or style_at < 0
        or script_at < 0
        or body_at < 0
        or not (title_at < meta_sides_at < style_at < body_at < script_at)
    ):
        findings.append(
            Finding(
                "file.order",
                "file order must be <title>, claude:viewport-fit-sides meta, the "
                "Google Fonts <link>, the <style> token block, markup, then the "
                "single <script> last",
            )
        )

    script_count = len(re.findall(r"<script\b", html, re.IGNORECASE))
    if script_count != 1:
        findings.append(
            Finding(
                "script.count",
                "expected exactly one <script> element, found " + str(script_count),
            )
        )

    positions = [script.find(_section(name)) for name in SECTION_ORDER]
    if any(position < 0 for position in positions) or positions != sorted(positions):
        findings.append(
            Finding(
                "script.sections",
                "script sections must appear in the order "
                + " -> ".join(SECTION_ORDER)
                + " (DATA, STATE, ENGINE, VIEWS, EVENTS, init)",
            )
        )

    # --- tokens ---------------------------------------------------------
    media_start = compact.find("@media(prefers-color-scheme:dark)")
    media_ok = False
    if media_start >= 0:
        media_end = _compact_block(compact, compact.find("{", media_start))
        media_ok = "color-scheme:dark" in compact[media_start:media_end]
    theme_start = compact.find('[data-theme="dark"]')
    theme_ok = False
    if theme_start >= 0:
        theme_end = _compact_block(compact, compact.find("{", theme_start))
        theme_ok = "color-scheme:dark" in compact[theme_start:theme_end]
    if not (media_ok and theme_ok):
        missing = []
        if not media_ok:
            missing.append("@media (prefers-color-scheme: dark)")
        if not theme_ok:
            missing.append(':root[data-theme="dark"]')
        findings.append(
            Finding(
                "tokens.color_scheme_dark",
                "both dark token blocks must declare color-scheme: dark; missing in "
                + ", ".join(missing),
            )
        )

    # --- phone layout ---------------------------------------------------
    if (
        "env(safe-area-inset-top,0px)" not in compact
        or "body::before" not in compact
        or "position:sticky" not in compact
    ):
        findings.append(
            Finding(
                "layout.safe_area",
                "the sticky bar must pad with env(safe-area-inset-top, 0px) and "
                "body::before must paint that inset band",
            )
        )
    if (
        "max(16px,env(safe-area-inset-left,0px))" not in compact
        or "max(16px,env(safe-area-inset-right,0px))" not in compact
    ):
        findings.append(
            Finding(
                "layout.gutters",
                "gutters must be max(16px, env(safe-area-inset-left/right, 0px)) so "
                "landscape on a notched phone does not clip text",
            )
        )
    if "max-width:760px" not in compact:
        findings.append(
            Finding("layout.measure", "main must be max-width: 760px for a readable line")
        )
    if "min-width:0" not in compact or "overflow-x:hidden" not in compact:
        findings.append(
            Finding(
                "layout.no_horizontal_scroll",
                "text-holding flex/grid children need min-width: 0 and the page "
                "needs overflow-x: hidden, or the layout scrolls sideways at 400px",
            )
        )
    if ".wrap{overflow-x:auto" not in compact:
        findings.append(
            Finding("layout.table_wrap", "tables must scroll inside .wrap { overflow-x: auto }")
        )

    # --- accessibility --------------------------------------------------
    if (
        'role="tablist"' not in html
        or "aria-selected" not in html
        or 'role="tabpanel"' not in html
    ):
        findings.append(
            Finding(
                "a11y.tablist",
                'tabs need role="tablist", aria-selected, and role="tabpanel" regions',
            )
        )
    if ":focus-visible" not in compact or "outline:" not in compact:
        findings.append(
            Finding("a11y.focus_visible", ":focus-visible must draw a visible outline")
        )
    if "@media(prefers-reduced-motion:reduce)" not in compact:
        findings.append(
            Finding("motion.reduced", "prefers-reduced-motion must be honoured in CSS")
        )

    # --- storage --------------------------------------------------------
    key_match = re.search(r"""const\s+STORAGE_KEY\s*=\s*["']([^"']+)["']""", script)
    key_literals = set(
        re.findall(r"""localStorage\.(?:getItem|setItem|removeItem)\(\s*["']([^"']+)["']""", script)
    )
    if (
        not key_match
        or not _VERSIONED_KEY.search(key_match.group(1))
        or len(key_literals) > 1
    ):
        findings.append(
            Finding(
                "storage.key",
                "exactly one versioned localStorage key must carry all persistence "
                "(for example 'tool.v1')",
            )
        )
    if _localstorage_outside_try(script):
        findings.append(
            Finding(
                "storage.try",
                "every localStorage read and write must sit inside try/catch; private "
                "mode and quota errors otherwise blank the page",
            )
        )
    if "if (!raw)" not in script or "if (saved)" not in script:
        findings.append(
            Finding(
                "storage.empty_render",
                "the empty-storage path must be explicit: a null read and a hydrate "
                "guard, so first launch renders the defaults",
            )
        )

    # --- clipboard ------------------------------------------------------
    if "navigator.clipboard.writeText" in script:
        call_at = script.find("navigator.clipboard.writeText")
        chain = script[call_at:_statement_end(script, call_at)]
        clipboard_ok = (
            ".catch(" in chain
            and "document.execCommand(\"copy\")" in script
            and 'createElement("textarea")' in script
            and "function toast(" in script
        )
    else:
        clipboard_ok = False
    if not clipboard_ok:
        findings.append(
            Finding(
                "clipboard.fallback",
                "copy must call navigator.clipboard.writeText in the click handler with "
                ".catch falling back to a textarea + document.execCommand('copy') and a "
                "toast",
            )
        )
    if "btn-copy-md" not in html or "btn-copy-json" not in html:
        findings.append(
            Finding(
                "clipboard.export_formats",
                "copy-as-Markdown and copy-as-JSON must always be present",
            )
        )

    # --- feature-gated contracts ---------------------------------------
    if "dictation" in declared:
        dictation_ok = (
            "window.SpeechRecognition || window.webkitSpeechRecognition" in script
            and "continuous = true" in script
            and 'dispatchEvent(new Event("input"' in script
            and "button.hidden = true" in script
        )
        if not dictation_ok:
            findings.append(
                Finding(
                    "dictation.contract",
                    "dictation must use SpeechRecognition || webkitSpeechRecognition, set "
                    "continuous = true, append final results, dispatch an input event, and "
                    "hide itself with a toast when unsupported",
                )
            )
    if "restore" in declared:
        restore_ok = (
            'type="file"' in html
            and "FileReader" in script
            and "readAsText" in script
            and "btn-restore-paste" in html
        )
        if not restore_ok:
            findings.append(
                Finding(
                    "restore.contract",
                    'restore needs both a paste path and <input type="file"> read through '
                    "FileReader",
                )
            )
    if "two_tap_clear" in declared and "Tap again to confirm" not in script:
        findings.append(
            Finding(
                "two_tap.contract",
                'a destructive action must relabel to "Tap again to confirm" and need a '
                "second tap",
            )
        )

    # --- download guard -------------------------------------------------
    scan = _blank_out(script, r"function\s+download\w*\s*\(")
    guards = _spans_after(scan, r"if\s*\(\s*location\.protocol")
    unguarded = [
        match.start()
        for match in re.finditer(r"download", scan)
        if not _inside(guards, match.start())
    ]
    if unguarded or ("location.protocol === \"file:\"" not in script and re.search(r"download\w*\(", script)):
        findings.append(
            Finding(
                "download.guard",
                'download anchors may only be built inside if (location.protocol === "file:")',
            )
        )

    # --- dialogs and hygiene -------------------------------------------
    for token in ("alert(", "confirm(", "prompt("):
        if token in script:
            findings.append(
                Finding(
                    "dialog.native",
                    "no " + token + ") -- native dialogs are blocking and unstyleable; use "
                    "the two-tap pattern and toasts",
                )
            )
            break
    if "window.print" in script:
        findings.append(
            Finding("print.window", "no window.print: export is copy or download, not print")
        )
    if re.search(r"\bfetch\s*\(", script):
        findings.append(
            Finding("network.fetch", "no fetch(): the tool must open with no network")
        )
    if re.search(r"<iframe\b", html, re.IGNORECASE):
        findings.append(
            Finding("markup.iframe", "no <iframe>: embedded documents do not load from file://")
        )
    bad_hosts = sorted({host for host in _hosts(html) if host not in FONT_HOSTS})
    if bad_hosts:
        findings.append(
            Finding(
                "hosts.external",
                "external hosts other than fonts.googleapis.com/fonts.gstatic.com: "
                + ", ".join(bad_hosts),
            )
        )
    for match in _TAG_WITH_ATTR.finditer(html):
        tag = match.group(0)
        if tag.lower().startswith("<a") and 'href="' not in tag and "href='" not in tag:
            continue
        if not re.search(r"""\sid\s*=\s*["'][^"']+["']""", tag):
            findings.append(
                Finding(
                    "ids.controls",
                    "control without a stable id: " + tag[:60],
                )
            )
            break

    # --- content --------------------------------------------------------
    parsed_block = _data_block_span(html)
    if parsed_block is None:
        findings.append(
            Finding(
                "data.block",
                "the document must carry one `const DATA = {...}` block generated from the "
                "content file",
            )
        )
    else:
        start, end, raw = parsed_block
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
            findings.append(
                Finding("data.block", "the DATA block is not valid JSON")
            )
        if data is not None:
            outside = html[:start] + html[end:]
            for leaf in _string_leaves(data):
                if len(leaf) >= MIN_CONTENT_LEAK and leaf in outside:
                    findings.append(
                        Finding(
                            "content.engine",
                            "content "
                            + repr(leaf[:40])
                            + " ("
                            + str(len(leaf))
                            + " chars) appears outside the DATA block; code must stay "
                            "content-free",
                        )
                    )
                    break

    return findings


# ---------------------------------------------------------------------------
# Spec / data loading and the CLI
# ---------------------------------------------------------------------------


def spec_from_dict(payload: Any) -> ToolSpec:
    """Build a :class:`ToolSpec` from the JSON shape the CLI accepts."""
    if not isinstance(payload, dict):
        raise ToolSpecError("the spec file must contain a JSON object")
    for required in ("name", "tabs", "storage_key", "fonts", "tokens"):
        if required not in payload:
            raise ToolSpecError("the spec is missing required key " + repr(required))
    tabs_payload = payload["tabs"]
    if not isinstance(tabs_payload, list) or not tabs_payload:
        raise ToolSpecError("tabs must be a non-empty list")
    tabs = []
    for item in tabs_payload:
        if not isinstance(item, dict):
            raise ToolSpecError("each tab must be an object with id, label, view")
        for key in ("id", "label", "view"):
            if key not in item:
                raise ToolSpecError("a tab is missing " + repr(key))
        tabs.append(TabSpec(id=item["id"], label=item["label"], view=item["view"]))
    tokens_payload = payload["tokens"]
    if not isinstance(tokens_payload, dict):
        raise ToolSpecError("tokens must be an object with light and dark maps")
    tokens = Tokens(
        light=tokens_payload.get("light", {}),
        dark=tokens_payload.get("dark", {}),
    )
    features = payload.get("features", list(FEATURE_ORDER))
    if isinstance(features, str):
        features = features.split()
    return ToolSpec(
        name=payload["name"],
        tabs=tabs,
        storage_key=payload["storage_key"],
        fonts=tuple(payload["fonts"]),
        tokens=tokens,
        features=set(features),
    )


def load_spec(path: str | Path) -> ToolSpec:
    """Read a JSON spec file (or a directory containing ``spec.json``)."""
    target = Path(path)
    if target.is_dir():
        target = target / "spec.json"
    if not target.is_file():
        raise ToolSpecError("spec file not found: " + str(target))
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ToolSpecError("spec file is not valid JSON: " + str(exc)) from exc
    return spec_from_dict(payload)


def _read_yaml(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # noqa: PLC0415 - optional at import time, required for YAML
    except ModuleNotFoundError as exc:  # pragma: no cover - PyYAML is installed
        raise ToolSpecError(
            "reading " + str(path) + " needs PyYAML (pip install pyyaml), or supply JSON"
        ) from exc
    return yaml.safe_load(text)


def _read_data_file(path: Path) -> Any:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    if suffix in (".yaml", ".yml"):
        return _read_yaml(path)
    raise ToolSpecError(
        "unsupported data file " + str(path) + "; use .yaml, .yml or .json"
    )


def load_data(path: str | Path) -> Any:
    """Load content from one YAML/JSON file, or merge a directory of them."""
    target = Path(path)
    if target.is_dir():
        files = sorted(
            item
            for item in target.iterdir()
            if item.is_file() and item.suffix.lower() in (".yaml", ".yml", ".json")
        )
        if not files:
            raise ToolSpecError("no .yaml/.yml/.json files in " + str(target))
        merged: dict[str, Any] = {}
        for item in files:
            merged[item.stem] = _read_data_file(item)
        return merged
    if not target.is_file():
        raise ToolSpecError("data path not found: " + str(target))
    return _read_data_file(target)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.factory.build.single_file_tool",
        description="Build one self-contained .html tool from a spec and a content file.",
    )
    parser.add_argument("--spec", required=True, help="JSON spec file")
    parser.add_argument(
        "--data", required=True, help="YAML or JSON content file, or a directory of them"
    )
    parser.add_argument("--out", required=True, help="path of the .html file to write")
    parser.add_argument(
        "--quiet", action="store_true", help="suppress the per-finding report"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: build, write, lint. Non-zero exit if any gate fails."""
    args = _build_parser().parse_args(argv)
    try:
        spec = load_spec(args.spec)
        data = load_data(args.data)
        document = render_single_file_tool(spec, data)
    except ToolSpecError as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(document, encoding="utf-8")
    findings = lint_single_file_tool(document)
    if not args.quiet:
        print("wrote " + str(out_path) + " (" + str(len(document)) + " bytes)")
        if findings:
            for finding in findings:
                print(str(finding))
        else:
            print("lint: clean")
    return 1 if findings else 0


if __name__ == "__main__":  # pragma: no cover - exercised via the CLI
    raise SystemExit(main())
