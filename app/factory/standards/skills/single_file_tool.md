# Skill: single-file tool

One `.html` file that a program lead can mail to a cohort. Every line below is a gate: the generator
(`app/factory/build/single_file_tool.py`) emits to it and `lint_single_file_tool(html)` fails closed on it.

- [ ] Check ONE `.html` file: no build step, no server, no bundler — the emitted document has exactly one `<script>` open tag and exactly one `</script>` close tag, and opens from a phone's file browser and a web viewer.
- [ ] Check fixed file order: `<title>`, then `<meta name="claude:viewport-fit-sides" content="cover">`, then exactly one Google Fonts `<link>`, then `<style>` with the token block first, then markup, then ONE `<script>`; inside the script the section order is DATA (const blocks, content only) → STATE (load/save) → ENGINE (pure functions) → VIEWS (render functions returning HTML strings) → EVENTS (bind on the rendered root) → init.
- [ ] Check tokens: `:root` holds the light values; `@media (prefers-color-scheme: dark) :root:not([data-theme="light"])` and `:root[data-theme="dark"]` hold the same dark values and each declares `color-scheme: dark`; `body` sets `background` and `color` from tokens; no literal colour (`#hex`, `rgb()`, `hsl()`) appears outside the token blocks.
- [ ] Check layout: a sticky program bar at top using `env(safe-area-inset-top,0px)`; `body::before` paints the inset band; gutters are `padding-left`/`padding-right: max(16px, env(safe-area-inset-*))`; `main` is `max-width: 760px`; the tab strip is `role="tablist"` with `aria-selected`; every flex/grid child holding text has `min-width: 0`; tables sit inside `.wrap{overflow-x:auto}`; the document works at 400px with no horizontal scroll.
- [ ] Check persistence: ONE localStorage key, versioned `"<app>.v1"`; every read and write is inside `try`/`catch`; the page renders correctly with storage empty.
- [ ] Check copy: `navigator.clipboard.writeText` is called inside the click handler, its `.catch` falls back to a `textarea` + `execCommand("copy")`, and a toast fires on success.
- [ ] Check dictation: `window.SpeechRecognition || window.webkitSpeechRecognition`; the button stays hidden until supported; `continuous = true`; final results are appended to the target textarea and an `input` event is dispatched so state saves; `onerror` hides the button with a toast.
- [ ] Check export: copy-as-Markdown and copy-as-JSON are always available; download links appear ONLY when `location.protocol === "file:"`; restore works from a paste box and from an `<input type=file>` read through `FileReader`.
- [ ] Check destructive actions: two-tap (the button relabels "Tap again to confirm"); no `alert(`, no `confirm(`, no `prompt(`.
- [ ] Check controls and motion: every form control has a stable `id`; `:focus-visible` shows an outline on buttons and tabs; `prefers-reduced-motion` is respected.
- [ ] Check containment: no external host except `fonts.googleapis.com` and `fonts.gstatic.com`; no `fetch(`; no `<iframe>`.
- [ ] Check content never in code: the DATA block is generated from YAML/JSON at build time and ENGINE/VIEWS/EVENTS carry no literal from the content — `assert_no_content_in_code` refuses any content string of 12+ characters that shows up in the generated code.

## Verification (non-normative)

```sh
python -m app.factory.build.single_file_tool --spec app/factory/examples/executive_programs.tool.json \
  --data <dir-of-track-yaml> --out factory_outputs/executive-programs/index.html
python -m app.factory.build.single_file_tool --lint factory_outputs/executive-programs/index.html
python -m pytest tests/test_single_file_tool.py -q
```

`--lint` prints `line: detail` per failing gate and exits 1 when anything fails; zero findings is green.
