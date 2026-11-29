# Delivery Service Platform

A Queensland (Gold Coast and Brisbane) delivery/service marketplace. Subcontractors
of any trade publish a profile and a priced service menu in AUD, choose the suburbs
they will work in, set recurring availability and time off, and upload compliance
documents. Customers search by suburb and date, book an open slot, and pay into an
escrowed ledger; 30% is platform commission and 70% goes to the contractor, released
only when the customer confirms satisfaction.

## Run

```sh
pip install -c constraints.txt -r requirements.txt -r requirements-dev.txt
export STORAGE_PATH=$PWD/data
export PLATFORM_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000/` for the operator console and paste the platform token.
`GET /health` answers 503 until the process, credentials (`PLATFORM_TOKEN`),
persistent disk, database and Alembic head are all healthy.

## Settings the operator must supply

| Setting | Purpose |
| --- | --- |
| `PLATFORM_TOKEN` | Bearer token for the platform tenant (no baked default; boot-time requests fail closed without it). |
| `TENANT_TOKENS` | Additional tenants as `token:tenant, token:tenant`. |
| `APPROVED_PRINCIPALS` | Comma-separated principals allowed to grant certification or decide a dispute. Free text is refused. |
| `STORAGE_PATH` | Writable persistent directory for the SQLite database (or set `DATABASE_URL` for Postgres). |
| `PORT` | Port uvicorn binds (default `8000`). The image healthcheck probes `127.0.0.1:8000`, so either keep `PORT=8000` or override `HEALTHCHECK` to your port. |
| `BACKUP_DIR` | Where `python -c "from app.backup import create_backup; print(create_backup())"` writes snapshots (default `$STORAGE_PATH/backups`). |
| `APP_REVISION`, `APP_MARK` | Optional release identity echoed by `/health`. |
| `PLATFORM_COUNTRY`, `PLATFORM_CURRENCY` | Declared locale (`AU`, `AUD`); never typed into code. |
| `PLATFORM_TAX_RATE` | GST rate used by the ledger's configurable tax field. |
| `PLATFORM_RATE_PLATFORM_COMMISSION` | Overrides the declared 30% commission in `docs/money_settings.json`. |
| `SMTP_*`, `SENDGRID_API_KEY`, `GOOGLE_*` | Real delivery/integration credentials. Without them the relevant connector answers a declared placeholder refusal. |

Escrow card acquiring and contractor payouts are a declared placeholder until a
merchant account is supplied; `POST /v1/escrow_payments_and_commission_split`
answers `503` with `error_kind: unavailable` naming
`CARD_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_E_G_STRIPE_PLACEHOLDER_UNTIL_A_MERCHANT_ACCOUNT_IS_SUPPLIED_CREDENTIALS`.
The simulated ledger itself (holds, releases, refunds, 30/70 split, GST treatment
field) is implemented in `app/actions/escrow_payments_and_commission_split.py`.

## Answer envelope and formulas

Every dispatched answer — POST, GET, list, refusal, placeholder — returns one
envelope. The handler payload is under `record`; `authority` states which layer
produced the answer (`layer`, `precedence_layer`, `label`, `source`,
`capability_id`, `block_ids`); `formula` is `null` when nothing was computed and
otherwise carries `{formula_id, version, inputs_digest, outputs}` plus its
`address`/`source`. The builder lives in `app/dispatch.py`
(`dispatch_action` / `result_envelope`) and is idempotent, so no handler can
opt out.

Formulas are registered by declaration in `app/formulas.py` and called through
`evaluate(formula_id, inputs, context)`. Unknown ids and inputs that violate a
declared contract raise typed errors. Kernel identities are used by address
(`universal:tax_amount_v1`, `net_from_gross`, `gross_from_net`, `proration`,
`contribution_margin_ratio`); `commission_split`, `price_line` and
`money_round` are labelled **improvised, no Store coverage** in
`app/formulas/writer_definitions.jsonl`, `app/formulas/new_domain_candidates.jsonl`
and `docs/provenance/provenance.json`.

## Surface

- `GET /v1/capabilities` — declared capabilities, fields and constraints.
- `POST /v1/{capability}` — create a record (tenant taken from the bearer token).
- `GET /v1/{capability}` and `GET /v1/{capability}/{id}` — list / read.
- `POST /v1/rag/ingest`, `GET|POST /v1/rag/query` — content-addressed document
  memory; empty until documents are supplied.
- `GET /health`, `GET /metrics`.

All money is AUD and read through `app.money_settings`; every rate is a named
setting. The database schema lives in Alembic (`alembic/versions/0001_baseline.py`,
one table per capability entity, each carrying `tenant_id`).

## Deploy and operate

- Entrypoint: `scripts/entrypoint.sh` runs `alembic upgrade head` before uvicorn
  listens. A slow first migration can exceed the image's 20s start period plus
  3x10s retries; run migrations as a pre-deploy one-shot if your database is
  large, then start the service.
- Build locally: `docker build -t delivery-platform .` then
  `docker run -p 8000:8000 -e PLATFORM_TOKEN=... -v "$PWD/data:/app/data" delivery-platform`.
  The image healthcheck probes port 8000 (see `PORT` above).
- Backup (SQLite): `python -c "from app.backup import create_backup; print(create_backup())"`
  — uses SQLite's backup API, so WAL commits are included. `scripts/backup.sh`
  needs a host with `sqlite3`/`pg_dump`; the slim image does not ship those CLIs.
- Rollback: `scripts/rollback.sh <revision>` records the target revision for the
  operator/deploy dashboard and prints a `rollback.performed` event; it does not
  downgrade a schema or restore data. Roll the image back in the platform
  dashboard and restore a backup if the schema must move backwards.
- Blocked/expiring data: compliance rows carry `expires_on`; the console shows it
  per row and the dashboard capability reports expiring documents and blocked
  customers.

## Tests

```sh
python -m pytest -q
python scripts/factory_checks.py
```
