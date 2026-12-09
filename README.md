# Carpet Cleaning Booking System

A booking and customer-record platform for a carpet-cleaning business with a
network of contractors. Customers are captured once and deduplicated; each
booking carries the service, property/rooms, requested time, quoted price and
a status that moves enquiry → quoted → booked → in progress → completed →
paid. Bookings are assigned by the office (the default path) or offered in the
optional claim pool. Quotes and invoices are generated from a booking, with
tax and deposit read from operator settings rather than typed into the code.
A document slot accepts a price list / procedures file and answers questions
from it, citing the source document and line range.

## Run

```sh
pip install -r requirements.txt -r requirements-dev.txt
export STORAGE_PATH=/var/lib/carpet-booking
export PLATFORM_TOKEN=<long random token>
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The Docker image runs the same path (`scripts/entrypoint.sh`: migrate, then
serve) and its healthcheck asks `GET /health`, which is fail-closed: process,
persistent disk, database and Alembic head must all pass.

## Settings the operator must supply

| Setting | What it is |
| --- | --- |
| `PLATFORM_TOKEN` | bearer token for the platform tenant (no baked token) |
| `TENANT_TOKENS` | optional `token:tenant` pairs for further tenants |
| `PLATFORM_TENANT` | optional tenant name for `PLATFORM_TOKEN` (default `local`) |
| `STORAGE_PATH` | writable directory holding the database and backups |
| `DATABASE_URL` | optional Postgres URL; absent means SQLite under `STORAGE_PATH` |
| `PLATFORM_COUNTRY` / `PLATFORM_CURRENCY` | declared locale for money documents |
| `PLATFORM_TAX_RATE` | tax rate as a fraction (e.g. `0.1`); unset = tax withheld |
| `PLATFORM_RATE_DEPOSIT` | deposit rate as a fraction; unset = deposit withheld |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | outbound mail; unset = delivery unavailable and reported as such |
| `CONTRACTOR_TOKENS` | optional `token:contractor_id` pairs; a listed token opens the field view scoped to that contractor and cannot read another's jobs |

No currency, tax rate or deposit is assumed: when a setting is absent the
money document says so and carries no figure.

## Claim pool (optional)

Office assignment is the default: `POST /v1/office_dispatch_view` ties a job to
a contractor (with a ranking of who fits). The claim pool is the marked
option, off unless asked for: `POST /v1/claim_pool_mode_optional` with
`mode=claim_pool, operation=offer` places an offer, and the first contractor
to `operation=accept` takes it; a second acceptance is refused.

## Documents and retrieval

`POST /v1/rag/ingest` stores an uploaded price list or procedures file as a
content-addressed, immutable document (sha256 of its bytes). The index is
empty until a document is supplied. `GET|POST /v1/rag/query` answers from the
tenant's own documents only, citing the source document id, stored record id
and line range, with the authority label of the layer the text came from.
`GET /v1/rag/documents/{document_id}` returns the document and its chunk line
ranges. The same surface is reachable through
`POST /v1/document_upload_and_price_list`.

## Layout

- `app/actions/<capability>.py` — one handler per capability (agent-authored)
- `app/routes.py` — bearer-auth HTTP surface, validation, tenant-scoped persistence
- `app/models.py` — `MODELS`, field declarations, money/quantity typing
- `app/store.py`, `app/db.py`, `app/migrations.py`, `alembic/` — persistence
- `app/dispatch.py` — the only path to the vendored, path-locked Store blocks
- `app/static/index.html` — the operator console (Factory-owned)
- `docs/` — provenance and the writer's record

## Tests

```sh
python -m pytest -q                 # everything
python -m pytest -q -m "not pilot"  # code-phase gate
```
