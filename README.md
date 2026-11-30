# Construction Machine Hire Fleet Operations Platform

Single-manager operations platform for a Sydney plant hire business running
85 individually tracked machines: asset register, customer/site records,
availability-checked hires, AUD rate card and quotes with 10% GST, GST-separated
invoices and receivables, delivery/pickup run sheets, servicing with workshop
downtime, and pre/post-hire condition reports.

## Run

```sh
pip install -c constraints.txt -r requirements.txt
export STORAGE_PATH=/app/data           # the one persistence root
export PLATFORM_TOKEN=<per-deployment>  # bearer token the operator uses
export PLATFORM_COUNTRY=AU
export PLATFORM_CURRENCY=AUD
export PLATFORM_TAX_RATE=0.10           # Australian GST
export TENANT_TOKENS=<token>:<tenant>   # optional further tenants
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`GET /health` is fail-closed (process, disk, database, migrations). `GET /metrics`
reports request count and p95 latency. `GET /` serves the operator console;
`GET /v1/capabilities` lists the 17 capability routes.

## Settings the operator must provide

- `STORAGE_PATH` — writable persistence root (SQLite `platform.db` under it).
- `PLATFORM_TOKEN` — the platform-tenant bearer token; never baked into the image.
- `TENANT_TOKENS` — optional `token:tenant` pairs for further tenants.
- `PLATFORM_COUNTRY`, `PLATFORM_CURRENCY` — declared locale fallback.
- `PLATFORM_TAX_RATE` — GST rate used for inclusive quotes and derived GST.
- `PLATFORM_RATE_<NAME>` — any other operator-owned rate.
- `DATABASE_URL` — optional Postgres; absent means SQLite under `STORAGE_PATH`.
- `GOOGLE_*`, `SMTP_*` — optional connectors; without them the affected
  capability reports `blocks_unavailable` and keeps its local record.

## Money

All amounts are AUD. Country, currency and tax rate are read at run time from
`app.money_settings`; no country code, currency code or tax rate is typed in
code. Money is declared as `money`, the units it is multiplied by as
`quantity`, and arithmetic that scales money uses the operator setting.

## Domain rules enforced

- Machine `machine_status` ∈ available / on_hire / in_workshop / off_hire / sold.
- Hire end may not precede hire start; a machine double-booked over overlapping
  dates is refused.
- Workshop downtime recorded on a service blocks the machine from booking.
- Rate card class ∈ excavator / road_sweeper / bobcat / forklift /
  plate_compactor / roller_compactor / power_generator; hire type dry or wet.
- Receipts, balances and overdue flags are computed per customer statement.
