# Concrete Pour Management Platform

A platform for site teams, contractors, supervising engineers, quality managers and client
representatives to run every concrete pour from planning to closeout: planned volume (formula 1),
inspection requests and hold release, volume reconciliation (formula 2), temperature readings and
mass concrete checks (formula 7), early strength (formula 3), formwork striking (formula 4),
cylinder strength and 28-day acceptance (formulas 5 and 6), curing time (formula 8),
non-conformances, recurrence risk, daily pour diaries, evidence, the document library and a
grounded assistant.

The three uploaded authority files are shipped in `app/seed/` and loaded into every customer's
assistant folder and document library as data:

- `document:1_TEACHING_CONCRETE_POURS.md`
- `document:2_ENCODED_DATA_CONCRETE_POURS.md`
- `document:3_FORMULAS_CONCRETE_POURS.md`

## Stated size and targets

- 50 concurrent users
- 20,000 stored records
- 100 simultaneous writes (all succeed with their own stored id and all are stored)
- measured (never estimated) p95 answer time target: **1.0 s** on operational routes

`scripts/load_test.py` measures latency percentiles and concurrent write success against a running
instance. It never starts a server.

## Deploy settings (environment only)

No secret is written into code or files. `AUTH_SECRET` (32 characters or more) and
`DATA_ENCRYPTION_KEY` are required deploy secrets: the product refuses to start when either is
missing, instead of inventing a random process-local value that would end sessions and make stored
encrypted originals unreadable after a restart. Set real values in the deployment environment (see
`.env.example`); `scripts/deploy.sh` also checks them before starting the image.

| Setting | Purpose |
|---|---|
| `DATA_DIR` | Folder for the SQLite database (when `DATABASE_URL` is empty), encrypted originals, audit waiting files, notification outbox and assistant state. |
| `DATABASE_URL` | Empty uses `DATA_DIR/app.db` (SQLite); or a PostgreSQL address such as `postgresql+psycopg://user:pass@host/db`. |
| `AUTH_SECRET` | Required. Random text, 32 characters or more. Signs access tokens, refresh tokens and the audit chain. Startup is refused when it is missing or shorter than 32 characters. |
| `DATA_ENCRYPTION_KEY` | Required. Secret used to derive the AES-256-GCM key. Evidence and document originals are encrypted at rest with AES-256-GCM using this key and decrypted only on an authorised download. Startup is refused when it is missing. |
| `TIME_ZONE` | Deploy time zone for date-dependent rules. Default: **UTC**. Every date-dependent rule reads today from one place (`app/clock.py`) using the project's zone, else this setting. |
| `FIRST_ADMIN_EMAIL` | The one account e-mail that onboarding may make the first administrator. Empty means no first administrator is granted. |
| `MAX_UPLOAD_MB` | Upload limit per file in MiB. Default 25. |
| `EMAIL_PROVIDER` | `sendgrid`, `ses` or `smtp` for the direct email path. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SENDGRID_API_KEY`, `AWS_REGION`, `DEFAULT_FROM_EMAIL` | Provider settings used only for addresses the product already holds. |
| `SMTP_URL` | `smtp://[user:pass@]host[:port]`, `smtps://` or `smtp+starttls://` for the notification block SMTP channel. |
| `NOTIFY_WEBHOOK_URL`, `NOTIFY_WEBHOOK_SECRET` | Signed webhook channel (HMAC-SHA256 over the payload). |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `OPENAI_BASE_URL`, `AI_MODEL` | AI provider settings. Never asked for at build time, never shown, stored or logged. With none set the product starts and all else works; the question route answers with a status saying no AI model is connected. |

### First administrator

Set `FIRST_ADMIN_EMAIL` to the person's e-mail **before** onboarding. That person registers, then
confirms their e-mail address through the one-time notice delivered by the product (the
deploy-named `FIRST_ADMIN_EMAIL` address is also treated as confirmed by the operator's setting),
then calls `POST /api/onboarding/organization` with `confirm_email` equal to the signed-in e-mail.
Only then is the account granted administrator plus the four project roles. Whoever signs up first
is never made administrator; while `FIRST_ADMIN_EMAIL` names nobody, onboarding creates no
administrator.

## Identity, password policy and TOTP

- Passwords are hashed with bcrypt through the `user_auth` block. Policy: **12 to 128 characters**;
  too short and too long are both refused in words, with the field named.
- Sign-in returns a short-lived bearer access token and a single-use refresh token. A refresh
  rotates into a new pair; a spent, reused or made-up token is refused and the session ends.
- `POST /api/auth/change-password` requires the present password and ends every other session.
- E-mail confirmation is raised by registration itself as a one-time notice through notification
  only (never in the reply); `POST /api/auth/confirm-email/start` resends it.
- Forgotten password: `POST /api/auth/forgot-password` sends a one-time reset token through
  notification only; unknown addresses are refused and the token is never returned in a reply.
- Authenticator-app codes (TOTP): `POST /api/auth/totp/setup`, `/totp/confirm`, `/totp/stop`.
  Each code works once. An administrator can clear a member's lost or unreadable authenticator
  with `POST /api/admin/members/{user_id}/clear-totp`, after which the member enrols again with a
  fresh secret and keeps their records.
- An administrator can close a leaving person's account with
  `POST /api/admin/members/{user_id}/close`; the account is blocked and every record they entered
  is preserved.

## Tenancy, roles and the sole-practitioner rule

Each organisation is a customer. Records of another customer are invisible: reading answers 404,
never 403 and never the record. The customer comes from the signed-in caller only.

Project roles: `contractor`, `supervising_engineer`, `quality_manager`, `client_representative`,
`admin`. A deciding role is granted only by somebody holding `admin`.

Sole-practitioner rule: nobody approves, decides or closes what is their own while another holder
of the deciding role exists on the project (refused 403). Where no other holder exists the decision
is recorded with `same_person: true` and the person's name, and the record shows it was one and the
same person.

Approval withdrawal: `POST /api/approvals/{approval_id}/withdraw` takes a reason, keeps the old
approval visible (status `withdrawn`, who, when and why) and reopens dependent striking
assessments so the old approval no longer holds.

## Evidence and documents

- Evidence uploads (pours, inspection requests, non-conformances, diaries) compute SHA-256 through
  `file_hasher`, encrypt the original with AES-256-GCM before storage and keep originals immutable.
  A replacement is a new file with a reason; the old one stays visible and `is_current` is false.
- `GET /api/evidence/{id}` shows whose it is (`uploaded_by_name`), `is_expired`,
  `used_before_count` and replacement history. `GET /api/evidence/{id}/file` returns the original as
  uploaded. Approvers can open the file where they decide.
- Documents (PDF, Word, Excel or plain text) are uploaded once, kept as encrypted originals, and
  indexed into a per-customer, per-project collection so they are found by what they say even with
  no AI model connected. Access is limited to holders of a role on that project.
- The three authority files are seeded into every project's document library on creation and for
  existing projects at startup.

## Notifications, escalations and outbox

The product's own events notify held people only (inspection request sent, result recorded, NCR
review due, disposition awaiting approval, repair ready to verify, late NCR, acceptance failure,
major volume deviation). No user can name a free address: `POST /api/notifications/notify` accepts
only a held member of the caller's customer.

Notices are stored first and delivered by the durable dispatcher outside the request. A slow,
refusing or absent provider delays only its own message; failed notices stay open for retry,
in-flight sends are marked `unsure` on restart and never sent twice, and a restart loses none.
`POST /api/notifications/send-open` runs one delivery pass; `POST /api/escalations/run` scans for
escalations.

## Assistant

`POST /api/projects/{project_id}/assistant/questions` calls the Store's `kernel_harness`
conversation block. The product serves it with the three authority files and a checked formula
catalogue as data, records each turn in its own `assistant_turns` table, and removes a figure with
no source or one that does not match its source. A figure the model worked out itself is kept and
shown as such. With no AI model connected the route still answers a signed-in person, with
`ai_connected: false` and status `unavailable`. Administrators see connection status at
`GET /api/admin/ai/status` and can try it at `POST /api/admin/ai/test`.

## Formulas and limits

- Formula 1 planned volume; formula 2 volume reconciliation; formula 3 early strength (maturity);
  formula 4 formwork striking; formula 5 cylinder strength; formula 6 28-day acceptance;
  formula 7 mass concrete check; formula 8 curing time.
- Comparisons use exact decimal arithmetic (45.7 − 25.7 is exactly 20.0 and passes); rounding is
  half-up for display only.
- Every calculation is stored as an immutable result carrying inputs, formula, unit, defaults used
  with their sources, and any project/admin override. A figure used on the day stays with the
  result after a default is changed.
- Administrators change dated reference figures at `PUT /api/admin/settings/limits` with a source;
  project overrides are set at `PUT /api/projects/{project_id}/settings`; the stricter applicable
  figure wins and its origin is shown.
- Early strength is labelled "Formwork support only; not an acceptance result" and is refused when
  no temperatures were recorded.

## Corrections and history

Every record type has a correction route that keeps the old version and its history, requires a
reason, and restates dependent figures (for example correcting a temperature reading restates the
early strength and dependent striking assessments and reopens a special approval; correcting a
test restates rolling averages). Corrections are allowed while a record is open and after it is
locked (approved, closed). A closed pour takes no new readings, tests or inspections until it is
reopened with a reason; the old closure stays visible.

## Records, registers and exports

- Append-only per-customer audit ledger built on the `audit` block, linked by hash so changes,
  removals, insertions or cut-offs are found and named, including after a restart. Query and verify
  at `GET /api/audit?verify=true`.
- Registers: pours awaiting inspection, inspection requests by age and result, tests due at 28
  days, striking due, open non-conformances by status/age/severity, strength not accepted, volume
  deviations, recurring defects. Per-user dashboard layout; the user is always the token's.
- Exports as Word, Excel or PDF through the `document_writer` block: whole files, tables with
  headers repeated across pages, numbers kept numeric, times in the project's zone, and text that
  begins with a spreadsheet formula character neutralised before it reaches the writer.

## Operations runbook

### Backup

```sh
DATA_DIR=/srv/concrete-pour-data BACKUP_DIR=/srv/backups sh scripts/backup.sh
```

Creates a timestamped archive of `DATA_DIR` (including the SQLite database and WAL files, encrypted
originals, outbox and assistant folders) plus a SHA-256 manifest. With a PostgreSQL
`DATABASE_URL`, `pg_dump --format=custom` writes a dump and its digest is appended to the manifest.

### Restore

```sh
DATA_DIR=/srv/concrete-pour-data bash scripts/restore.sh /srv/backups/concrete-pour-<stamp>.tar.gz
```

Restores into an empty `DATA_DIR`, checks the manifest digest, restores the PostgreSQL dump when
one is present, checks the store answers and verifies every customer's audit chain. It exits
non-zero when verification fails.

### Deploy

```sh
DATA_DIR=/srv/concrete-pour-data AUTH_SECRET=... DATA_ENCRYPTION_KEY=... sh scripts/deploy.sh
```

Builds the image, starts it on `${PORT:-8000}`, waits for `/health` and fails non-zero when
unhealthy. `Dockerfile` installs with `factory_stamped/constraints.txt`, copies `factory_stamped/`,
the whole `vendor/store/` and `vendor/blocks/`, runs `uvicorn app.main:app --host 0.0.0.0 --port 8000`,
exposes 8000 and defines a real health check against `/health`.

### Health

`GET /health` answers `200 healthy` only when `DATA_DIR` is writable and the product's store
answers; otherwise `503 unhealthy`. `scripts/healthcheck.sh` calls it with a timeout and exits
non-zero when unhealthy.

### Rollback

```sh
PREVIOUS_IMAGE_TAG=concrete-pour-platform:<previous> AUTH_SECRET=... DATA_ENCRYPTION_KEY=... sh scripts/rollback.sh
```

Starts the previous image with the same verified settings, mounts the same `DATA_DIR` and waits for
`/health`. Database migrations are additive (the schema step creates missing tables/columns) so a
previous image reads the same store.

### Disaster recovery

1. Keep `BACKUP_DIR` on a separate volume; schedule `backup.sh` (for example hourly) and copy the
   latest archive and manifest off-site.
2. Keep `AUTH_SECRET` and `DATA_ENCRYPTION_KEY` in a secret manager, **not** in the backup. Without
   `DATA_ENCRYPTION_KEY` stored originals cannot be read; without `AUTH_SECRET` sessions must be
   renewed and the audit chain is verified with a new secret.
3. On loss, provision an empty `DATA_DIR`, restore the newest verified archive with
   `scripts/restore.sh`, start the image with the same settings, confirm `/health` and
   `GET /api/audit?verify=true`, then run `POST /api/notifications/send-open` for queued notices.
4. Recovery objective: restore within 1 hour of a verified archive; recovery point: last
   scheduled backup (hourly).

### Uptime monitoring

- Liveness/readiness: `GET /health` (container `HEALTHCHECK` every 30 s for production).
- Metrics: `GET /metrics` serves Prometheus text (in the JSON reply field `metrics`, or as
  `text/plain` when asked) carrying the request count, error count and measured latency percentiles
  (p50/p95/p99).
- Target uptime: 99.9% monthly on operational routes; p95 answer time target 1.0 s.
- Alert on `/health` non-200 for two consecutive probes, error rate > 1%, or p95 > 1.0 s.

## Tests

The whole suite runs with one plain command from the product root:

```sh
python -m pytest
```

CI (`.github/workflows/ci.yml`) installs constrained requirements and dev requirements, runs that
same whole-suite command as its one test step, then runs `pip-audit -r requirements.txt` and
`bandit -r app -q`.

## Security notes

- No fixed token or password is accepted; sign-in secrets come from the deploy environment only.
- Security headers are set on every response (CSP, frame denial, no-sniff, referrer policy).
- Uploaded originals are AES-256-GCM encrypted at rest; original bytes are returned only on an
  authorised download.
- Evidence and document access is limited to project role holders of the same customer.
