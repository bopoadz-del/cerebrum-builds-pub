# Civil-Works Contracts Administration

A single-contract contracts-administration platform for one civil-works
contract in the UAE. All money is held in the currency configured by the
operator (`PLATFORM_CURRENCY`, or `docs/declared_locale.json`).

## What it does

- **Interim payment certificates** (`/v1/payment_certificate_lifecycle`):
  measured/claimed value, assessed value, previously certified, deductions,
  retention line, delay-damages line and net amount due, driven through
  `draft → submitted → reviewed → certified → paid`.
- **Retention** (`/v1/retention_auto_calculation`): calculated from the
  configured retention rate and cap, with a running ledger balance and
  releases at practical completion / defects-liability expiry. No retention
  figure is written into the code; if no rate is configured the deduction is
  reported as unconfigured rather than assumed.
- **Delay damages** (`/v1/delay_damages_accrual`): accrued from the tracked
  contractual completion date (or a recorded extension of time), capped, with
  a visible `days late × rate` calculation trail.
- **Client-reviewer sign-off** (`/v1/client_reviewer_signoff_routing`):
  issued certificates are routed to the external client reviewer and stay
  non-final until an approved decision is recorded.
- **Contract settings** (`/v1/contract_commercial_settings`): contract sum,
  retention terms, delay-damages terms, completion date and certification /
  interest terms — the single source every calculation reads from.
- **Roles** (`/v1/role_based_permissions`): contracts manager, quantity
  surveyor, site engineer, finance and client reviewer; the client reviewer
  is restricted to sign-off of issued certificates.
- **Audit history** (`/v1/certificate_audit_history`): who changed what and
  when, replayable.
- Reused Store blocks: `code`, `config`, `review`, `team`, `workflow`,
  `notification`.

## Run

```sh
pip install -c constraints.txt -r requirements.txt
export STORAGE_PATH=/var/lib/contracts
export PLATFORM_TOKEN=<a long random token>
export PLATFORM_CURRENCY=AED
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Migrations run at boot (`alembic upgrade head`) and the entrypoint refuses
to serve if they fail. The operator console is served at `/` and discovers
the capabilities from `GET /v1/capabilities`.

## Settings the operator must supply

| Setting | Purpose |
| --- | --- |
| `PLATFORM_TOKEN` | Bearer token for the platform tenant (required). |
| `TENANT_TOKENS` | Optional `token:tenant` pairs for further tenants. |
| `PLATFORM_COUNTRY`, `PLATFORM_CURRENCY` | Declared jurisdiction/currency (falls back to `docs/declared_locale.json`). |
| `STORAGE_PATH` | Directory holding the SQLite database (or set `DATABASE_URL` for Postgres). |
| `BACKUP_DIR` | Optional backup directory. |

Contract commercial figures (contract sum, retention %, cap, release terms,
delay-damages rate and cap, completion date) are set through
`POST /v1/contract_commercial_settings` — they are not environment defaults.

## Tests

```sh
python -m pytest -m "not pilot" -q
```
