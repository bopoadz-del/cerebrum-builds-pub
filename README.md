# Construction Commercial Management Platform

A commercial-management platform for a single civil-works contract in the
United Arab Emirates, billed in AED. It is operated by a five-person team with
role-based permissions: contracts manager, quantity surveyor, site engineer,
finance, and client reviewer.

## What it does

- **Interim payment certificates** — the QS raises a certificate against
  measured work / bill-of-quantities lines; it moves through review, approval
  and issue with a status trail, and issue routes client-reviewer sign-off.
- **Commercial settings** — retention percentage, retention cap, release
  trigger, delay-damages daily rate, cap and grace days, and VAT treatment are
  entered per contract, with the acting platform role stored on the version.
  A POST stores a settings version (`settings_action` is not part of the write
  contract); reads are the GET routes. Nothing commercial is hard-coded.
- **Retention ledger** — retention is calculated from each certificate using
  the configured terms and carried as a running withheld/released balance.
- **Delay damages** — calculated from the configured rate once a completion
  date is missed, deducted up to the configured cap, and traced back to the
  missed completion date.
- **Client reviewer sign-off** — issuing a certificate emits the sign-off
  request; the route persists it through the notification block, and the
  reviewer's response is recorded against the certificate with the original
  routing time kept durably.
- **Billing** — the platform's own certificate ledger, reported in the declared
  currency (AED unless the operator sets another) with the measured certificate
  count; there is no external accounting hop.
- **Role-based permissions** — the five roles gate raise, review, approve,
  issue, configure, respond, view and export.
- **Contract document grounding** — contract and BOQ text can be ingested later
  as content-addressed records with clause-level provenance; the capability is
  dormant until sources are supplied.
- **View and export** — certificates, retention balances and delay deductions
  are rendered inside the platform (JSON, CSV, HTML). There is no Xero,
  QuickBooks, SAP or Excel integration.

## Run it

```sh
pip install -c constraints.txt -r requirements.txt
export STORAGE_PATH=/var/lib/construction
export PLATFORM_TOKEN=<a random platform token>
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The container entrypoint runs `alembic upgrade head` before serving and the
healthcheck calls `GET /health`.

## Settings the operator must supply

| Variable | Meaning |
| --- | --- |
| `STORAGE_PATH` | Persistent directory for the SQLite database and backups |
| `PLATFORM_TOKEN` | Bearer token for the platform tenant (no default ships) |
| `TENANT_TOKENS` | Optional `token:tenant,token:tenant` pairs for further tenants |
| `DATABASE_URL` | Optional Postgres URL; unset means SQLite under `STORAGE_PATH` |
| `BACKUP_DIR` | Optional backup directory (default `<STORAGE_PATH>/backups`) |
| `PLATFORM_COUNTRY` / `PLATFORM_CURRENCY` | Override the declared locale (`docs/declared_locale.json`, AE/AED) |
| `SMTP_HOST` (or `SENDGRID_API_KEY`) | Delivers client-reviewer sign-off by email; unset queues it on the webhook outbox |
| `NOTIFY_WEBHOOK_URL` | Delivers client-reviewer sign-off and other notices by signed webhook; unset queues them on the declared outbox |

Commercial figures are per-contract settings entered through
`/v1/commercial_settings_control`; they are not environment defaults. VAT is
applied only when a contract's `vat_enabled` setting is on, at that contract's
configured `vat_rate`.

## Capabilities

`interim_payment_certificates`, `commercial_settings_control`,
`retention_ledger`, `delay_damages_deduction`, `client_reviewer_signoff`,
`role_based_permissions`, `contract_document_grounding`,
`certificate_view_and_export`, `audit`, `billing`, `code`, `construction`,
`review`, `team`.

Every capability answers `POST /v1/<capability>` and `GET /v1/<capability>`
(plus `GET /v1/<capability>/<id>`). `GET /v1/capabilities` publishes the
accepted fields; the served console uses it to build its forms.

## Formula provenance

- VAT uses the kernel definition `universal:tax_amount_v1`.
- Retention withholding uses the same kernel definition
  `universal:tax_amount_v1`, applied to the certified amount at the
  contract's configured retention rate, with the configured cap as a ceiling.
- Delay damages use the kernel definition `universal:late_fee_simple_v1`,
  applied with the contract's configured daily rate and a one-day basis, with
  the configured cap as a ceiling and the missed completion date carried on
  every deduction.
- Every answer carries the authority label of the layer it came from: a
  certificate carries the overall label plus the retention, delay-damages
  and VAT component labels, and the export repeats them beside the figures.
  The kernel definitions are in
  `app/cerebrum_product_kernel/formulas/universal_definitions.json`; the
  product's use of them is recorded in
  `app/formulas_data/writer_definitions.jsonl`.
