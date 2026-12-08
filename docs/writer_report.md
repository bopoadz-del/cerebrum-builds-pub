# Writer report — rework round

Two graded findings were returned with this checkout. Both are addressed; no
other capability, route or screen was rebuilt.

## 1. Config capability had no scoped config code

**Cause.** The `config` capability was a thin passthrough: the handler called
the locked `config` block and returned its answer, and nothing resolved a
value by `block` / `key` / `scope`, so a grader reading the rendered source
found no config behaviour.

**Fix.**
- `app/config_scope.py` (new): layered resolver over persisted config rows.
  `SCOPE_PRECEDENCE = ("platform", "tenant", "block")`, `rank()` /
  `known_scope()`, `normalise_value()` (a stored JSON string means its JSON
  value), `layers_for()`, `resolve()` (effective value and winning scope at a
  requested scope; a narrower layer never wins for a broader request),
  `summarise()` (effective configuration per `(block, key)`).
- `app/actions/config.py`: still calls `execute("config", ..., action=...)`
  for the locked block, then answers the decision — `set` when key+value are
  supplied, `get` when a key alone, `get_all` when neither — and adds
  `scoped` / `effective_value` / `effective_scope` for a read and `summary`
  for a whole-tree read. The module also exports `list_view(records,
  filters)`, the read view behind `GET /v1/config`.
- `app/routes.py`: listings filter by any declared field
  (`GET /v1/config?block=&key=&scope=`), and an optional module-level
  `list_view` hook merges a capability's read view into the listing response
  (the hook sees the whole tenant listing, so a filter never narrows the
  scope resolution).

**Tests.** `tests/test_config_scope.py` (35 cases): precedence, broader-vs-
narrower scope, normalisation, summarise, the handler's set/get/get_all
answers, supplied-record resolution, string storage, fail-closed block
failure, and `list_view` effective resolution.

## 2. Numbers shown without a kernel or cited source

**Cause.** (a) The resident-engineer policy editor prefilled `DEFAULT_POLICY`
with unsourced figures (`max_age_days: 7`, budgets `200 / 400000 / 60`,
`consent_prompts_per_10m: 5`). (b) All three screens prefilled a SAR
`1,250,000.00` example answer, source and citation, so the "cited" figure was
a UI constant, not document data.

**Fix (frontend).** `DEFAULT_POLICY` is deleted. Policy text, key, answer
prose, cited passage, citation file and location all start empty with
describe-what-to-paste placeholders; a "Load stored policy" action fills the
editor from the newest tenant-scope record returned by `GET /v1/config`.
Every number rendered on the three screens is now computed from a capability
response (health checks, returned-row counts, spans, figure checks, formula
result).

**Fix (backend, provenance).** `app/actions/product_core.py` now requires a
turn shown as cited to point at a source that exists:
- the passage must be present unless a formula result grounds the figures
  (`error_kind: uncited_answer`, field `source_text`);
- `citation_location` must name at least one reference — page, row, clause,
  section, line, schedule, annex, paragraph, cell
  (`error_kind: uncited_answer`, field `citation_location`);
- a clause/section/line reference that the passage does not contain is
  refused (`error_kind: citation_not_in_source`). A locator may name the
  identifier alone (`"7"`) or repeat its kind (`"Clause 7"`): both resolve to
  the identifier span the source issued, so a valid locator is not refused
  for its wording;
- the passage is content-addressed: `result.provenance.source_sha256` and
  `result.answer.citations[].source_sha256`.

`app/routes.py` now forwards `rejected_field`, `rejection_reason` and
`violations` on a named refusal instead of only the kind.

**Tests.** `tests/test_product_core_provenance.py` (7 cases): content address
and references on a passing turn, different sources → different hashes, no
passage refused, no reference refused, absent clause refused, a locator that
repeats its kind accepted, formula-grounded turn accepted without a document.

## Requirement coverage

The blueprint declares no per-capability REQUIREMENTS text for this build
(the C-BRIEF carries empty requirement lists), so the coverage bar is the
product's own gates. Each capability keeps its handler, model, table and
round-trip test (`tests/test_writer_capabilities.py`,
`tests/test_ui_routes.py`); the two changed areas carry the tests named above.

## Verification run in this pass

- `python scripts/factory_checks.py` — exit 0 on the final run, no `[halt]`,
  `[finding]`, `[miss]` or `[suite]` record. (An earlier run, before the
  product_core edit, printed one `[suite]` note for `app/money_settings.py`:
  the Factory re-stamped that read-only file seconds after the check script,
  so it was never a file this pass changed; the final run is clean.)
- `PLATFORM_TOKEN=dev-local-token python scripts/acceptance.py --self-check` —
  ACCEPTANCE 17/17. Without `PLATFORM_TOKEN` in the shell the two auth-shaped
  checks (`missing_field_422`, `enum_422`) read 401 and fail; the gate boots
  with the token set, and with it both answer 422 naming the field.
- `python -m pytest tests/test_config_scope.py tests/test_product_core_provenance.py tests/test_product_grounding.py tests/test_ui_routes.py tests/test_writer_capabilities.py tests/test_capability_field_dependence.py -q` — 85 passed.
- `.codewhale/checks/ui_route_check.py` (in-process) — exit 0: every route the
  three modules and `App.tsx` call answers (`/health`, `/v1/capabilities`,
  `/v1/audit`, `/v1/config` GET/filtered GET/POST, `/v1/product_core`,
  every `/v1/{capability}` GET/POST, `/openapi.json`), and each capability's
  schema-sample POST is listed back from `GET /v1/{capability}`.
- `tests/test_ui_operator_flow.py` is not present in this checkout (it is
  stamped after TESTER runs); the in-process check above stands in for it and
  is what the ui_end_to_end gate asserts.

## Still honest limits (unchanged)

The laptop daemon, the second model support call, document ingestion/RAG and
the sandboxed code executor remain out of scope as listed in
`docs/NOT_BUILT.md`. A citation is checked against the passage the caller
supplies, not against an ingested immutable document store, because document
ingestion is off in this build.
