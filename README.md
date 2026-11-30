# Delivery Service Platform

A delivery-service subcontractor marketplace for the Gold Coast and Brisbane,
Queensland, Australia. Subcontractors self-serve a profile, a service menu, the
suburbs they choose to be active in, and their own availability; customers
browse and book them by suburb + availability through the customer UI. Money is
held in an escrow ledger with the platform split released to the contractor only
on customer sign-off. Certification is AI-assisted (rule-based extraction) and
granted by the owner. Customer blocking and contractor dispute cases are
enforced by declared rules.

## Run it

```
pip install -c constraints.txt -r requirements.txt -r requirements-dev.txt
python -c "from app.migrations import upgrade_head; upgrade_head()"
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Docker: `docker build . && docker run -p 8000:8000 -e PLATFORM_TOKEN=... .`
The entrypoint migrates the mounted `STORAGE_PATH` and then serves.

Open `/` and paste a platform token: the operator console discovers every
capability from `/v1/capabilities` and drives its routes.

## Settings the operator must supply

| Setting | Meaning |
| --- | --- |
| `PLATFORM_TOKEN` | Bearer token for the platform tenant (required) |
| `TENANT_TOKENS` | `token:tenant,token:tenant` pairs for further tenants |
| `STORAGE_PATH` | Persistent disk (SQLite lives at `platform.db`) |
| `DATABASE_URL` | Optional Postgres URL; absent means SQLite under `STORAGE_PATH` |
| `PLATFORM_COUNTRY` / `PLATFORM_CURRENCY` | Declared as AU / AUD in `docs/declared_locale.json`; read at run time |
| `PLATFORM_RATE_PLATFORM_SPLIT` | The owner's platform split (0.30 = 30%) |
| `PLATFORM_TAX_RATE` | Tax rate for money paths that need it |
| `APPROVED_PRINCIPALS` | Comma-separated principals allowed to grant certifications / decide cases |
| `GOOGLE_ACCESS_TOKEN` | Google Drive file listing (unavailable until set) |
| `LLM_API_KEY`, `LLM_MODEL` | Optional language-model connector; without them extraction is rule-based and says so |

## Declared placeholders

* `aud_escrow_and_payout_split` — card acquiring / escrow / contractor payouts
  need `STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS`.
  Until an operator supplies a merchant account the POST answers HTTP 503
  `error_kind: unavailable` and stores nothing.
* `calendar_sync_and_sms_notifications` — Google Calendar and SMS need
  `GOOGLE_CALENDAR_SYNC_CREDENTIALS` and `SMS_GATEWAY_TWILIO_CREDENTIALS`; the
  POST answers the same typed refusal.

## Open owner decision

Booking-confirmation mode — instant self-serve versus admin/dispatcher approval
per job — was never stated by the owner. Bookings are held at `offered` and the
`confirmation_mode` field is `pending_owner_decision`; nothing silently assumes
one mode.

## Layout

* `app/models.py` — capability models: FIELDS, CONSTRAINTS, MONEY/QUANTITY fields
* `app/actions/<capability>.py` — one handler per capability (`AUTHORED_BY`)
* `app/routes.py` — tenant-scoped HTTP routes; the route persists, handlers don't
* `app/dispatch.py` — loads each locked block from its exact vendored path
* `app/store.py`, `app/db.py` — one persistence root, SQLite or Postgres
* `alembic/versions/` — the schema (one table per capability + queue)
* `app/static/index.html` — Factory operator console (served at `/`)
* `tests/` — code-phase suite plus the domain counter-cases

## Tests

```
python -m pytest tests -m "not pilot"     # code-phase gate
python scripts/factory_checks.py          # writer behaviour probe
python scripts/acceptance.py --self-check # acceptance floor
```
