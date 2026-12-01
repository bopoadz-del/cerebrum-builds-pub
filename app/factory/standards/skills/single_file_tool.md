# Skill: Single-File Tool

A *single-file tool* is one self-contained `.html` document a person opens
straight from their phone's file browser. It has no build step, no server, no
package install, and no network dependency beyond one Google Fonts stylesheet
that degrades to a system font stack when offline.

The contract below is **graded**. Each bullet is one gate. The generator
(`app/factory/build/single_file_tool.py`) emits files that pass every gate, and
`lint_single_file_tool(html)` returns exactly **one `Finding` per failed gate**
(never a pile of findings for one mistake) with a stable `code` so a rebuild can
be told apart from a new defect. Gate codes are written in parentheses.

## A. Delivery shape

- **One `.html` file, nothing else.** Markup, CSS and JS ship in the same
  document; the tool still works when copied to a phone, mailed as an
  attachment, or opened from `file://`. No build step, no bundler output, no
  companion `.css`/`.js`, no server process, no `npm install`, no login.
  (`file.self_contained`) — a `<script src=...>`, a `type="module"` script, or
  an external stylesheet fails the gate.
- **Fixed file order.** `<title>`, then
  `<meta name="claude:viewport-fit-sides" content="cover">`, then exactly ONE
  Google Fonts `<link>`, then ONE `<style>` whose *first* block is the design
  token block, then the markup, then exactly ONE `<script>` at the end of
  `<body>`. (`file.order`) — the stylesheet must precede markup so first paint
  is themed, and the script must follow markup so every id it queries exists.
- **Fixed script section order.** Inside the single `<script>`, sections appear
  as `DATA -> STATE -> ENGINE -> VIEWS -> EVENTS -> init`, each opened by its
  own `/* ===== SECTION: NAME ===== */` banner, with the `init()` call last.
  (`script.sections`)

## B. Tokens and theming

- **Light and dark token blocks, both declaring `color-scheme`.** `:root`
  declares `color-scheme: light` plus every light token;
  `@media (prefers-color-scheme: dark)` re-declares `color-scheme: dark` plus
  every dark token; `:root[data-theme="dark"]` ALSO declares
  `color-scheme: dark` with the same dark tokens; `:root[data-theme="light"]`
  restores the light set. Both dark blocks carrying `color-scheme: dark` is the
  gate: with it the UA paints form controls, scrollbars and the canvas in dark
  mode instead of leaving white wells inside a dark page.
  (`tokens.color_scheme_dark`)

## C. Phone layout

- **Sticky bar that respects the notch.** The header is `position: sticky;
  top: 0` and pads itself with `env(safe-area-inset-top, 0px)`, while
  `body::before` paints that same inset band (fixed, full width, height
  `env(safe-area-inset-top, 0px)`) so content scrolled under the notch never
  shows through as a bright strip. (`layout.safe_area`)
- **Safe-area gutters.** Horizontal gutters are
  `max(16px, env(safe-area-inset-left, 0px))` and
  `max(16px, env(safe-area-inset-right, 0px))`; bottom padding is
  `max(24px, env(safe-area-inset-bottom, 0px))`. A bare `16px` fails in
  landscape on a notched phone. (`layout.gutters`)
- **Readable measure.** `main` is `max-width: 760px; margin: 0 auto` — a long
  line on a 6" phone is the most common failure of otherwise correct tools.
  (`layout.measure`)
- **No horizontal scroll at 400px.** Text-holding flex and grid children carry
  `min-width: 0` (a flex item defaults to `min-width: auto` and refuses to
  shrink, which is what actually pushes the page wide), long words may break,
  and the page itself is clipped with `overflow-x: hidden`.
  (`layout.no_horizontal_scroll`)
- **Tables scroll inside their own box.** Every table sits in
  `.wrap { overflow-x: auto }`; the page never scrolls sideways because one
  column is wide. (`layout.table_wrap`)

## D. Interaction and state

- **Tabs are real tabs.** `role="tablist"` on the container, one `role="tab"`
  button per section with `aria-selected` kept in sync, `aria-controls`
  pointing at a `role="tabpanel"` region, and roving `tabindex` so keyboard
  users can reach the strip. (`a11y.tablist`)
- **ONE versioned localStorage key.** All persistence uses a single key that
  carries its schema version (`...v1`), so a later release can migrate instead
  of parsing a stranger's leftovers. (`storage.key`)
- **Every read and write is inside `try`/`catch`.** Private mode, a
  storage-cleared device, and a quota-exceeded write all throw; unguarded access
  turns them into a blank page. (`storage.try`)
- **Correct render on empty storage.** First launch (no key, or the browser
  throws) shows the default tab, every bound field empty, and no console error.
  (`storage.empty_render`)
- **Copy via the clipboard API, called from the click handler.** The handler
  calls `navigator.clipboard.writeText(...)` directly in its user-gesture task
  and attaches `.catch(...)`; the rejection path falls back to an offscreen
  `textarea` + `document.execCommand("copy")` and reports through a toast.
  (`clipboard.fallback`)
- **Copy-as-Markdown and copy-as-JSON are always present.** Both are in the
  toolbar of every generated tool, regardless of which optional features the
  spec enables. (`clipboard.export_formats`)
- **Dictation, when offered, hides instead of failing.** The control asks for
  `SpeechRecognition || webkitSpeechRecognition`, hides itself when neither
  exists, sets `continuous = true`, appends only *final* results to the target
  field and dispatches an `input` event so persistence runs, then hides itself
  with a toast on `onerror`. (`dictation.contract`)
- **Download links only from `file:`.** Download markup and anchors are
  reachable only inside `if (location.protocol === "file:")`; under `http(s)`
  the export affordance stays hidden rather than producing a broken link.
  (`download.guard`)
- **Restore from paste and from `<input type="file">`.** Both paths accept the
  tool's own JSON, merge it into state, and re-render; the file path reads via
  `FileReader`. (`restore.contract`)
- **Destructive actions need two taps.** The control keeps its label until the
  first tap, then relabels to exactly `Tap again to confirm` (with a timeout
  that resets it); no `alert`, `confirm` or `prompt` anywhere.
  (`two_tap.contract`, `dialog.native`)

## E. Accessibility and hygiene

- **Stable id on every control.** Every `<button>`, `<input>`, `<textarea>`,
  `<select>` and `<a>` the script touches has an `id`, so event wiring is by id
  and never by position or by styling class. (`ids.controls`)
- **Visible focus.** `:focus-visible` draws a 2px `outline` with offset on
  buttons, links, tabs and fields — a tap-only UI is still driven by keyboards
  and switch devices. (`a11y.focus_visible`)
- **Reduced motion is honoured.** `@media (prefers-reduced-motion: reduce)`
  collapses animation and transition durations. (`motion.reduced`)

## F. Network and content

- **No external host except the font CDN.** The only permitted origins are
  `fonts.googleapis.com` and `fonts.gstatic.com`; there is no `fetch`, no XHR,
  no WebSocket, no iframe, no analytics, no CDN script — the tool must open on
  a plane. (`hosts.external`, `network.fetch`, `markup.iframe`)
- **No `window.print`.** Printing a single-file tool from a phone file browser
  is not a supported path; export is copy/download instead. (`print.window`)
- **Content never lives in code.** Markup, CSS and JS are content-free: the
  document is generated from YAML/JSON at build time and embedded as a single
  `const DATA = {...}` block that the engine reads. A string value of 12 or more
  characters appearing anywhere outside that DATA block fails the build
  (`ToolSpecError` at render time for view strings; `content.engine` from the
  linter for the finished document). Content is *data*, never a hardcoded
  literal, so one template serves every program. (`data.block`, `content.engine`)

## Gates at a glance

| Gate code | Fails when |
| --- | --- |
| `file.self_contained` | external script/style tag, `type="module"` |
| `file.order` | `<style>` after markup, `<script>` not last, missing `<title>` or viewport-fit meta |
| `script.count` | zero or more than one `<script>` element |
| `script.sections` | section banners missing or out of `DATA->STATE->ENGINE->VIEWS->EVENTS->init` order |
| `tokens.color_scheme_dark` | either dark block lacks `color-scheme: dark` |
| `layout.safe_area` | no `env(safe-area-inset-top, 0px)` on the bar or no `body::before` band |
| `layout.gutters` | gutters not `max(16px, env(safe-area-inset-*))` |
| `layout.measure` | `main` not `max-width: 760px` |
| `layout.no_horizontal_scroll` | no `min-width: 0` on text-holding children, no page clip |
| `layout.table_wrap` | no `.wrap { overflow-x: auto }` |
| `a11y.tablist` | missing `role="tablist"`, `aria-selected`, `role="tabpanel"` |
| `a11y.focus_visible` | no `:focus-visible` outline |
| `motion.reduced` | no `prefers-reduced-motion` block |
| `storage.key` | key missing, not versioned, or more than one key literal |
| `storage.try` | a `localStorage` access outside a `try` block |
| `storage.empty_render` | a read path that assumes a stored value exists |
| `clipboard.fallback` | `writeText` without `.catch`, or no textarea/`execCommand` fallback, or no toast |
| `clipboard.export_formats` | Markdown or JSON copy missing |
| `dictation.contract` | no `SpeechRecognition || webkitSpeechRecognition`, no `continuous = true`, no `input` dispatch, not hidden when unsupported |
| `download.guard` | download reachable outside `location.protocol === "file:"` |
| `restore.contract` | no paste path or no `<input type="file">` + `FileReader` |
| `two_tap.contract` | no `Tap again to confirm` relabel |
| `dialog.native` | `alert(`, `confirm(`, `prompt(` |
| `ids.controls` | a control without an `id` |
| `hosts.external` | an `src`/`href` outside the font hosts |
| `network.fetch` | a `fetch(` call |
| `markup.iframe` | an `<iframe>` |
| `print.window` | `window.print` |
| `data.block` | no parseable `const DATA = {...}` block |
| `content.engine` | a data string of 12+ characters outside the DATA block |

## Using it

```bash
python -m app.factory.build.single_file_tool \
    --spec tool_spec.json --data content.yaml --out out/tool.html
```

The command builds the document, writes it, prints every lint finding
(`code: message`, one line each) and exits non-zero if any gate fails. A clean
build prints `lint: clean` and exits 0.
