# Product Platform

Hybrid Assistant — a cited-answer control plane for company staff. One tenant,
tens of users. Ten capabilities are driven over `/v1/{capability}`; every
answer carries the authority layer it came from and every record is stored
against the tenant resolved from the bearer token.

## Run

```sh
pip install -c constraints.txt -r requirements.txt
export PLATFORM_TOKEN=<random-token>
export TENANT_TOKENS=<token>:<tenant>       # optional further tenants
export STORAGE_PATH=/var/lib/product        # persistent disk
export LLM_BASE_URL=https://provider.example/v1
export LLM_API_KEY=<key>
export LLM_MODEL=<model>
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`alembic upgrade head` runs at boot (and `scripts/entrypoint.sh` runs it again
before serving). `app/db.py` decides the backend once: `DATABASE_URL` present
means Postgres, absent means SQLite at `STORAGE_PATH/platform.db`.

## Deploy (container)

The Factory Dockerfile builds the image, installs only the runtime
requirements, and runs the release gate at build time; a red suite refuses
the image. The image entrypoint (`scripts/entrypoint.sh`) migrates to head
and then serves, in that order.

```sh
docker build -t product-platform .
docker run --rm -p 8000:8000 \
  -e STORAGE_PATH=/app/data \
  -e PLATFORM_TOKEN=<random-token> \
  product-platform
```

Start it from the repository root: `alembic.ini` resolves `alembic/` and the
app package relative to the working directory. `PORT` selects the listen
port inside the container (default 8000).

## Settings the operator supplies

The service reads no secret at import; a missing setting fails the request
that needs it, not the process.

- `PLATFORM_TOKEN` — bearer token for the platform tenant (`local`). Required.
- `TENANT_TOKENS` — comma-separated `token:tenant` pairs. Optional.
- `DATABASE_URL` — Postgres DSN. Optional; SQLite under `STORAGE_PATH` otherwise.
- `STORAGE_PATH` — persistent disk for the SQLite file and backups.
- `BACKUP_DIR` — backup directory (default `STORAGE_PATH/backups`).
- `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` — OpenAI-compatible chat endpoint
  with tool calling. `app/llm.py` raises `LLMNotConfigured` naming what is absent.
- `APP_REVISION`, `APP_MARK` — rollback identity reported by `/health`.
- `PLATFORM_CODE_EXECUTION` — set to `1` to allow the `code` capability to
  execute (default: static analysis only; execution is refused).

Country, currency and tax are deliberately withheld: the customer declared no
country or currency. No money figure is assumed; `app/money_settings` raises
`MoneySettingMissing` when a setting is required and unset.

## Console

`app/static/index.html` is the operator console: it discovers capabilities
from `GET /v1/capabilities`, builds a form from the declared fields, and
POSTs/GETs the real capability routes. `GET /metrics` serves request count and
latency; `GET /health` is fail-closed on disk, database and migration head.

`frontend/` carries the three operator screens as buildable React/Vite
sources: `command_center` (runtime, capability catalogue, tenant policy, audit
trail, cited ask), `operational_chat` (cited-answer chat with live client
steps, Stop, typed spans and claim labels) and `resident_engineer` (policy
editor, stored config, answer-path test). Build them with
`npm --prefix frontend install && npm --prefix frontend run build`; when
`frontend/dist/index.html` exists `app/main.py` serves it at `/`, otherwise it
serves the shipped console.

## Cited answers

`POST /v1/product_core` turns prose into checked claims, never unchecked text:

- The cited passage (`source_text`, or `text`/`excerpt`/`quote` inside
  `citation_location`) is parsed into typed spans — number, percentage, money,
  date, duration, count, clause/section/page identifier — each with a stable
  span ID.
- Every numeral in `answer_text` must equal a typed span value or the result of
  the certified formula named by `formula_id`. A unit that contradicts its span
  (SAR in the source, USD in the answer) is refused; an unsupported figure is
  refused with `error_kind: ungrounded_figure`; a quotation must appear in the
  cited span text or the turn is refused.
- A passing turn returns `result.answer.claims[].cited_span_ids`,
  `result.answer.spans`, and `result.grounding` with one check per figure. The
  claim keeps its authority label (Certified / Your documents / Your formula /
  Your procedure).
- A turn shown as cited must point at a source that exists: the passage has to
  be present, `citation_location` must name at least one reference (page, row,
  clause, section, line, schedule, annex, paragraph, cell), and a clause /
  section reference the passage does not contain is refused with
  `error_kind: citation_not_in_source`. A missing passage or reference is
  refused with `error_kind: uncited_answer`.
- The cited passage is content-addressed: `result.provenance.source_sha256` and
  `result.answer.citations[].source_sha256` carry the SHA-256 of the exact text
  the figures were checked against, so an operator can verify the bytes. A
  formula-grounded turn (no document) returns an empty hash and
  `provenance.formula_grounded: true`.
- A formula is evaluated by `app/formulas` from kernel definitions; the number
  is never written by the model. The UI shows the formula result and its
  inputs.

## Config

`config` records are scoped `platform` < `tenant` < `block` and persisted one
per `(block, key, value, scope)` the caller sends. `POST /v1/config` runs the
config block and returns the turn's `scoped` resolution (`layers`,
`effective_value`, `effective_scope`, `overridden`); `GET /v1/config` lists the
tenant's records, can be filtered by any declared field
(`?block=...&key=...&scope=...`) and adds `effective`, the value each
`(block, key)` resolves to with the higher scope winning. The resolver lives in
`app/config_scope.py`; the scope of a record never changes the tenant it
belongs to.

## Honest limits

What this pilot deliberately does not build (daemon, model loop, second-pass
citation support, RAG surface, sandbox) is listed in `docs/NOT_BUILT.md`.

- The laptop daemon is out of scope for this pilot. The tenant policy the
  admin writes is stored as a tenant-scoped `config` record; the cloud does not
  claim a paired device, keystore-backed key or signed local audit chain.
- Citation checks prove a figure and quotation match the source text. Whether
  the passage means what the sentence says is a model judgement this build does
  not make; there is no second-model support call configured.
- Anything a laptop would relay to the cloud is no longer protected by the
  laptop. Group-size limits and budgets slow inference from many queries but do
  not stop it.

## Capabilities

`product_core` (cited-answer turn with per-claim authority labels and kernel
formula evaluation), `audit`, `auth`, `code`, `config`, `database`, `email`,
`image`, `notification`, `webhook`. Each locked block is loaded only from
`vendor/blocks/<id>/block.py` as pinned by `blocks.lock.json`.

## Tests

```sh
python -m pytest tests
```
