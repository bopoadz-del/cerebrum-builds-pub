# Melbourne Construction Prototype

A minimal construction platform for a small Melbourne site team: a project
and site register with an open-items dashboard, a defects / site QA log with
filtering and CSV export, and document Q&A grounded in uploaded drawings,
specs and ITP/safety procedures.

## Run

```sh
pip install -c constraints.txt -r requirements.txt -r requirements-dev.txt
export STORAGE_PATH=./data
export PLATFORM_TOKEN=<a random operator token>
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The container entrypoint (`scripts/entrypoint.sh`) migrates the disk
(`app.migrations.upgrade_head`) and then serves. `/health` answers 200 only
when the process, the persistent disk, the database and migrations are all
healthy; anything else is 503.

## Operator settings

| Setting | Meaning |
| --- | --- |
| `STORAGE_PATH` | Persistent disk for the SQLite database and uploads |
| `PLATFORM_TOKEN` | Bearer token every `/v1` route requires (fails closed without it) |
| `TENANT_TOKENS` | Optional `token:tenant` pairs for a second tenant |
| `BACKUP_DIR` | Backup directory (defaults to `$STORAGE_PATH/backups`) |
| `APP_REVISION` / `APP_MARK` | Deploy revision identity reported by `/health` |

Country, currency and tax are deliberately **not** set: no money-handling
feature is part of this prototype, so nothing assumes a currency. When one is
confirmed, the operator sets `PLATFORM_COUNTRY` / `PLATFORM_CURRENCY` (read by
`app.money_settings`) before a money path is enabled.

No external system is wired: files live in platform-owned storage under
`STORAGE_PATH/uploads`, and alerts use the notification block (email or MCP)
once `SMTP_HOST` or a provider key is configured.

## Tests

```sh
python -m pytest -m "not pilot"     # CODE gate
python scripts/factory_checks.py    # writer self-check
```
