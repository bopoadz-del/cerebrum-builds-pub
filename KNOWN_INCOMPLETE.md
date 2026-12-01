# Known incomplete / deferred

Everything below is stated so an operator can see what is real and what is
waiting on an input this checkout does not contain.

## Landed and verified

- Program kernel `app/cerebrum_product_kernel/programs/` (schema, calendar,
  rubric, modes, prompts, export, track.v1.schema.json), content-free.
- Domain packs `app/factory/standards/domain_packs/executive_programs/`
  (`coo.v1.yaml`, `ceo.v1.yaml`): 16 weeks, 9 h/week, 60/20/20, bands
  90/80/70/70, five criteria each, one deliverable per week with pages >= 1.
- Store block `program_engine` v1.0.0 under `vendor/blocks/program_engine`,
  pinned in `blocks.lock.json`, listed in `kits/platform/manifest.json` and
  `app/factory/shelves/factory_blocks.json`.
- Single-file tool skill `app/factory/standards/skills/single_file_tool.md`,
  generator/linter `app/factory/build/single_file_tool.py`, and a reference
  build at `factory_outputs/executive-programs/index.html` (`lint: clean`).
  `domain_packs_and_reference_build` re-renders that file from
  `examples/executive_programs.tool.json` + the packs, and lints/compares the
  owner's reference HTML when it is present under `examples/` or `docs/`.
- Every capability answers as a function of its request: content-addressed
  request/record digests (`app/actions/_support.py`), real credential matching
  and role permissions in `auth`, block-validated semver publishing in
  `version`, and an offline-honest `web` that reports what it resolved instead
  of passing a mock body off as a fetch.
- One prompt wording: `program_engine` and `session_modes_and_prompts` both
  load/validate the requested pack through the Store block and assemble the
  text with `app.cerebrum_product_kernel.programs.session_prompt`, so the API
  and the regenerated single-file tool cannot serve two revisions of the same
  prompt (`tests/test_program_capabilities.py`).
- The block's own contract is tested in `tests/test_program_engine_block.py`:
  registration + exports against the kernel, dual registration (shelf, kit
  manifest, lock), and `run()` parity for `load_track`, `markdown` and
  `restore`, plus error envelopes for an unknown operation and an unreadable
  document.
- All 20 capabilities: persisted models, routes, handlers, tenant isolation,
  fail-closed block calls, authorship markers. Handlers answer as functions of
  their declared fields (no canned result for a different request); the
  program capabilities reject invalid inline tracks/scores rather than
  substituting defaults.
- Boot works both ways: `scripts/entrypoint.sh` runs
  `app.migrations.upgrade_head`, and `python -m alembic upgrade head` runs
  `alembic/versions/0001_baseline.py` + `0002_lifecycle_audit.py` over
  `app.db.resolved_url()`.
- Tenancy: `TENANT_TOKENS` (token:tenant pairs) authenticates per tenant;
  `PLATFORM_TOKEN` is the optional operator token. Neither has a literal
  default; a request with no valid token is 401.
- `python -m pytest -q tests` → 175 passed.
- `python -m pytest -q -m "not pilot" tests` → 172 passed (3 deselected).
- `python -m pytest -q -m pilot tests` → 3 passed.
- `python scripts/factory_checks.py` → every capability fails closed.
- `python scripts/release_gate.py` → VERDICT: PASS (13 blocks, 20 stamped
  handlers).
- `PLATFORM_TOKEN=... STORAGE_PATH=... python scripts/acceptance.py
  --self-check` → 17/17 (gate-only inputs SKIP; without the env the harness
  cannot authenticate or find a writable disk, which is why the documented
  run sets both).

## Deferred, with the reason

- **Owner `exec-programs.html` byte comparison.** The reference artefact is
  not present in this checkout (the COO PROGRAM chat attachment was not
  mounted). The packs therefore carry coherent original content, and the
  reference-build check compares the generator with the committed reference
  and the linted contract, not the owner's file. Dropping the owner file into
  `examples/` makes the byte comparison runnable; no code change is needed.
- **Owner reference linter.** `domain_packs_and_reference_build` searches
  `examples/` and `docs/` for the owner's `exec-programs*.html`, lints it and
  compares it with the regenerated file. The artefact is not mounted in this
  checkout, so `owner_reference.present` is false and the comparison is
  reported as not run; the search is live and needs no code change.
- **Store registration copy.** `block_registry/program_engine/block.json`
  mirrors the Store registration and is gated against the vendored package by
  `store_block_and_quality_gates`. The canonical copy lives in the
  `Cerebrum-Blocks-pub` checkout; both are pinned in `blocks.lock.json`.
- **Store pin bump.** `program_engine` is pinned at the vendored commit
  (`2d6d16d…`). Bumping `store.pin` to the Store sha that introduced the block
  requires the `Cerebrum-Blocks-pub` checkout, which is not in this
  environment. The block's `block.json` and `block.py` digests verify.
- **PDF and OCR rasterisation.** The image does not ship PyMuPDF or
  Tesseract. When a caller supplies a document, `pdf` and `ocr` hand it to the
  Store `pdf`/`ocr` blocks first and report the block's refusal when this image
  has no parser, then fall back to their own reader; with no document they
  answer `awaiting_document`. Because those blocks refuse an absent file by
  contract, they are invoked per document rather than declared as
  unconditional `BLOCK_IDS` dependencies. Install `PyMuPDF` + `pytesseract`
  to let the blocks serve the request.
- **Postgres runtime.** `app/db.py` honours `DATABASE_URL` and the store takes
  every connection from it; the self-check cannot start a Postgres service,
  so `postgres_boot_200` is measured only by the Store gate.
- **Live connector / p95 / audit scan.** Gate-only inputs
  (`STORE_LIVE_CONNECTOR`, `STORE_BENCH_P95_MS`, `STORE_AUDIT_CLEAN`,
  `STORE_DOCKER_HEALTH`) are unset locally, so the self-check SKIPs them.
- **Administrator track editor.** The write surface ships as the
  `track_schema_kernel` capability: an administrator posts a `track_yaml`
  document, the handler validates it through the same `Track` model the packs
  use, and the route persists the record under the tenant. The operator
  console and `frontend/src/modules/command_center.tsx` drive that route.
  There is no separate file-upload endpoint writing YAML to the standards
  directory; that would be a different (and unaudited) write path.
- **Factory hardwiring scan findings.** The scanner flags identifiers and
  spec sentences that the brief itself requires (`never draft it for me`,
  `weights must sum to 100`, `load_track`, `1.0.0`, mode kinds). Those are
  engine contracts, not track content: no track name, theme, reading, case,
  decision question, deliverable or rubric wording is hardwired in code.
  `tests/test_no_hardwiring_programs.py` proves that by grepping kernel,
  factory and Store source for every pack string.
