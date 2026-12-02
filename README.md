# Executive-programs education platform

A pilot executive-education platform that runs structured COO and CEO programs
from YAML domain packs. It handles no money: no fees, payroll, tax or payment
surfaces.

## What it does

- **Program kernel** (`app/cerebrum_product_kernel/programs/`) — track.v1
  schema (pydantic, `extra="forbid"`), the six-session week calendar, the
  5×20 rubric with bands, the seven faculty modes, session/defense/jury prompt
  assembly, and Markdown/JSON export with restore. The implementation is the
  sealed Store kernel mirrored at `vendor/cerebrum/blocks/program_engine`
  (the `program_engine` block), re-exported here as the product-facing API.
- **Domain packs** (`app/factory/standards/domain_packs/executive_programs/`)
  — `coo.v1.yaml` and `ceo.v1.yaml`, 16 weeks each, 9 hours per week, weights
  60/20/20, bands A 90 / B 80 / C 70 / rewrite below 70. Content is data and
  is loaded at run time; no track word appears in code.
- **Single-file tool skill** (`app/factory/standards/skills/single_file_tool.md`)
  — the contract plus a real generator (`app/factory/build/single_file_tool.py`)
  that refuses content hardwired into view code, and
  `lint_single_file_tool(html)` — zero findings is green. The reference file
  is `factory_outputs/executive-programs/index.html`.
- **Capabilities** (`app/actions/`) — 25 capability handlers, each persisted to
  its own tenant-scoped table. The REUSE capabilities call their Store block
  (`audit`, `auth`, `code`, `education_v2`, `email`, `google_drive`, `image`,
  `microsoft_365`, `ocr`, `onedrive`, `pdf`, `program_engine`, `storage`,
  `team`, `validation`, `version`, `web`); a block refusal is propagated as
  `ok:false` and nothing is persisted.

## Run it

```sh
pip install -c constraints.txt -r requirements.txt
export STORAGE_PATH=./data
export PLATFORM_TOKEN=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Schema is applied at boot (`alembic upgrade head`), and the SQLite file is
switched to WAL once. `GET /health` is fail-closed; `GET /metrics` reports the
request count and latency. The operator console is served at `/`.

Docker: `docker build -t executive-programs . && docker run -p 8000:8000 -e PLATFORM_TOKEN=... -v exec-data:/app/data executive-programs`.

## Settings the operator must provide

| Setting | Meaning |
| --- | --- |
| `PLATFORM_TOKEN` | Bearer token for the platform tenant. Required; no default. |
| `TENANT_TOKENS` | `token:tenant` pairs for further tenants, comma separated. |
| `STORAGE_PATH` | Directory holding the SQLite file (default `./data`). |
| `DATABASE_URL` | Optional `postgres://` URL; when set the platform uses Postgres. |
| `BACKUP_DIR` | Where `scripts/backup.sh` writes backups (default `<STORAGE_PATH>/backups`). |
| `GOOGLE_*`, `ONEDRIVE_*`, `SMTP_*` / `SENDGRID_*` | Optional connector credentials. Without them the connector answers as a declared unavailability (`blocks_unavailable`) and stores nothing on the block's behalf. |

## Generate / lint the single-file tool

```sh
python -m app.factory.build.single_file_tool \
  --spec app/factory/examples/executive_programs.tool.json \
  --data app/factory/standards/domain_packs/executive_programs \
  --out factory_outputs/executive-programs/index.html
python -m app.factory.build.single_file_tool --lint factory_outputs/executive-programs/index.html
```

## Tests

```sh
python -m pytest tests -q
python scripts/factory_checks.py
python scripts/acceptance.py --self-check
```

## Authority and tenancy

Every `/v1` route requires a bearer token; the tenant is resolved from the
token, never from the payload. A record from another tenant answers 404.
Answers that come from the kernel carry their layer label (`app/authority.py`,
`precedence.v1`).
