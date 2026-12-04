# Stock List

A deliberately small, single-user stock list for one small retail shop on one
site. It does exactly three things:

1. add an item with its name, quantity and a reorder level the user sets per item;
2. change an existing item's quantity;
3. list the items whose quantity is below their own reorder level.

There are no roles, no multi-user access, no prices, payments, money, currency,
tax or payroll rules, no outside integrations and no document ingestion.
Nothing runs on a schedule: the low-stock comparison happens when it is asked
for, and nowhere else.

## Run it

```sh
pip install -c constraints.txt -r requirements.txt
STORAGE_PATH=./data PLATFORM_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(24))')" \
  python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The container entrypoint (`scripts/entrypoint.sh`) runs `alembic upgrade head`
before it starts the server; a failed migration refuses boot.

## What the operator must set

| Variable | Meaning |
| --- | --- |
| `PLATFORM_TOKEN` | Bearer token for the platform tenant. Required; there is no baked default. |
| `TENANT_TOKENS` | Optional `token:tenant` pairs for further tenants, comma separated. |
| `STORAGE_PATH` | Directory of the persistent disk (SQLite file, request log, backups). |
| `DATABASE_URL` | Optional Postgres URL. When set, the platform runs on Postgres instead of SQLite. |
| `LOCAL_DRIVE_ROOT` | Optional root the stock snapshots are written under (defaults to `STORAGE_PATH`). |
| `BACKUP_DIR` | Optional backup directory (defaults to `STORAGE_PATH/backups`). |

No country or currency is configured: the brief declares none, and this
product has no money field.

## HTTP surface

All `/v1` routes require `Authorization: Bearer <token>`.

- `POST /v1/add_stock_item` — `{name, quantity, reorder_level}`
- `POST /v1/update_item_quantity` — `{name, quantity}`
- `POST /v1/low_stock_list` — `{as_of?, max_items?}`; answers the short items
- `POST /v1/local_stock_store` — `{name, quantity, reorder_level}`; writes and reads back the snapshot file
- `POST /v1/audit` — `{action, event, resource_type?, details?}`
- `GET /v1/<capability>` — list this tenant's records
- `GET /v1/<capability>/{id}` — one record, 404 when it is not this tenant's
- `GET /v1/capabilities` — the capability and field declarations the console builds on
- `GET /health`, `GET /metrics`

## Blocks

`local_drive` and `audit` are vendored, locked blocks (see `blocks.lock.json`)
and are called through `app.dispatch.execute(action=...)`. Nothing re-implements
them under `app/`.

## Tests

```sh
python -m pytest -q -m "not pilot"   # code phase
python -m pytest -q -m pilot         # product phase (booted client)
```
