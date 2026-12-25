# Building Maintenance Platform — Dubai

A multi-tenant maintenance platform for a Dubai building maintenance company, in the UAE and in UAE dirhams (AED). The office keeps owners, buildings, assets, contractors and their licences and insurance, opens and follows work orders, manages spare parts in two stores, imports costs and budgets from Excel/CSV, compares budget with actual by building, issues VAT-bearing invoices to owners at the platform rate, produces monthly PDF and Excel reports per owner by e-mail, answers managers' plain-language questions from the company's own records with cited sources, and keeps a tamper-evident audit chain of who changed what.

The product records and reports. It does not move money, make payments or call outside business systems. Wherever money, a payment or a check is recorded only, the page, document and message say so in plain words, and whoever is to pay sees the whole sum (subtotal, VAT held apart, total) before agreeing.

## Quick start with Docker

```sh
cp .env.example .env
# fill in .env: AUTH_SECRET, FIRST_ADMIN_EMAIL/PASSWORD/NAME, PLATFORM_TAX_RATE, ...
docker build -t building-maintenance-platform .
docker run -d --name building-maintenance-platform -p 8000:8000 \
  -v "$PWD/data:/app/data" --env-file .env building-maintenance-platform
curl -s http://127.0.0.1:8000/health
```

Or use the scripts:

- `scripts/entrypoint.sh` is the container entrypoint: it validates `AUTH_SECRET` (32 random characters or more), creates `DATA_DIR`, and starts uvicorn for `app.main:app`.
- `scripts/deploy.sh` checks the required deploy settings, builds the image, and starts the container with `DATA_DIR` mounted.
- `deploy/docker-compose.yml` is a local deployment manifest mounting `DATA_DIR` and passing the deploy settings into the container.

The image builds with `pip install -c factory_stamped/constraints.txt -r requirements.txt`, copies `factory_stamped/`, `app/` and `vendor/`, exposes port 8000 and boots `uvicorn app.main:app --host 0.0.0.0 --port 8000`. The health route is `GET /health`: it answers healthy (HTTP 200) only when the product's own store answers, and unhealthy (HTTP 503) when the store cannot be reached.

## Deploy settings (environment)

Every setting is read from the environment. The product is started for its tests with only the settings named here.

| Setting | Default | Purpose |
|---|---|---|
| `DATA_DIR` | `data` (container: `/app/data`) | Folder for the SQLite store when `DATABASE_URL` is unset, original uploads under `tenants/<tenant>/files/`, generated documents, and the audit waiting folder. |
| `DATABASE_URL` | unset (uses `DATA_DIR/app.db`) | SQLite file or PostgreSQL address for the product's own tables, auth tables and audit chain. |
| `AUTH_SECRET` | none — required | 32 random characters or more; signs access tokens and locks authenticator secrets. There is no default and no fixed token or password is written in the product's code or files. |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Public base address of this deployment, used to build the one-time password reset link the product e-mails (`<PUBLIC_BASE_URL>/?reset_token=...`). On a real server set it to the address users reach, for example `https://maintenance.example.ae`. |
| `FIRST_ADMIN_EMAIL` | none | Names the first administrator together with the next two settings. The first administrator is never whoever signs up first. While these are unset or do not match, `POST /users` refuses and there is no administrator. |
| `FIRST_ADMIN_PASSWORD` | none | Password for the first administrator (8 to 72 bytes). |
| `FIRST_ADMIN_NAME` | none | Display name of the first administrator. |
| `OFFICE_ALERT_EMAIL` | unset | When it names a held office user in the tenant, that person receives office alerts; otherwise the first `office_manager` of the tenant is used. |
| `PLATFORM_COUNTRY` | `AE` (declared locale) | Two-letter country code from `factory_stamped/money_settings.py`. |
| `PLATFORM_CURRENCY` | `AED` (declared locale) | Three-letter currency code, read through `factory_stamped/money_settings.py`; never typed into code. |
| `PLATFORM_TAX_RATE` | none — required for money routes | VAT rate as a fraction (for example `0.05` is 5%). Read through `tax_rate()`. If missing, the request is refused with an error naming `PLATFORM_TAX_RATE`, never with a figure. |
| `PLATFORM_TIME_ZONE` | `Asia/Dubai` | The users' time zone. The stated defaults for this Dubai deployment are `PLATFORM_COUNTRY=AE`, `PLATFORM_CURRENCY=AED`, `PLATFORM_TAX_RATE=0.05` and `PLATFORM_TIME_ZONE=Asia/Dubai`. Every rule that depends on today (no date in the future, days waited, no-answer silence days, cover status, report periods, audit display times) reads the day from this one setting. |
| `STOCK_COVER_LOW_DAYS` | `30` | Days without movement after which a stock row is listed as having no movement. |
| `STOCK_COUNT_DIFF_PERCENT` | `10` | Percent difference between counted and recorded stock above which a count difference is listed. |
| `WORK_ORDER_SILENCE_DAYS` | `3` | Days after assignment before the `no_answer` exit is allowed. |
| `WORKER_INTERVAL_SECONDS` | `60` | Interval of the in-process worker that evaluates due alerts and retries open notices. |
| `LOCAL_DRIVE_ROOT` | unset | Additional folder the file hasher may read (`DATA_DIR` is always allowed). |
| `AUDIT_CHAIN_SECRET` | unset | Secret kept outside the database for the audit hash chain. With it, a chain rebuilt by somebody with database write access is found. |
| `EMAIL_PROVIDER` | unset; inferred | `smtp`, `sendgrid` or `ses`. If empty: `smtp` when `SMTP_HOST`/`SMTP_URL` is set, `sendgrid` when `SENDGRID_API_KEY` is set, `ses` when `AWS_REGION` is set. |
| `SENDGRID_API_KEY` | unset | Real SendGrid API key used when `EMAIL_PROVIDER=sendgrid`. |
| `SMTP_HOST` | unset | SMTP server host. |
| `SMTP_PORT` | `587` with a user, else `25`; `465` means SMTP over TLS | SMTP server port. |
| `SMTP_USER` | unset | SMTP login name (also the sender fallback). |
| `SMTP_PASS` | unset | SMTP login password. |
| `SMTP_URL` | unset | SMTP endpoint URL, for example `smtps://user:pass@host:465` or `smtp://host:587`. When set it is the single source of truth for the SMTP endpoint (host, port, user, password) and overrides `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASS`. |
| `AWS_REGION` | unset | Region for Amazon SES SMTP (`email-smtp.<region>.amazonaws.com`) when `EMAIL_PROVIDER=ses`. |
| `DEFAULT_FROM_EMAIL` | unset | Sender address for product e-mail. |
| `KIMI_API_KEY` | unset | Optional model key for manager chat; without it, answers are deterministic and built from the records. |
| `MOONSHOT_API_KEY` | unset | Alternative Moonshot/Kimi model key; same fallback. |

`factory_stamped/money_settings.py` reads `PLATFORM_COUNTRY` and `PLATFORM_CURRENCY` from the environment first, then `factory_stamped/declared_locale.json`; `PLATFORM_TAX_RATE` and any named rate have no default. The README names every setting the product reads, and these are the settings a real e-mail provider asks for (SMTP host/port/user/pass/URL or SendGrid API key or SES region).

## First administrator and accounts

The first administrator is the person a deploy setting names: `FIRST_ADMIN_EMAIL`, `FIRST_ADMIN_PASSWORD` and `FIRST_ADMIN_NAME`. Call `POST /users` with the same e-mail, password, name and `role: office_manager` (plus an `idempotency_key`). It is accepted only when no person exists yet and the request matches those settings. While those settings are unset it refuses with an error naming the missing setting. After the first administrator exists, `POST /users` requires a signed-in `office_manager` and refuses to create a second bootstrap administrator; create staff with `POST /admin/users`.

Passwords must be **at least 8 characters and at most 72 bytes**. A shorter password is refused with "the password needs 8 characters or more"; a longer one is refused with "the password is too long: 72 bytes at most, which is 72 plain letters" — in words like one that is too short. A signed-in person changes their own password with `POST /auth/change-password` by giving the present one (`old_password`) and the new one (`new_password`); this ends every other sign-in of theirs (the current session stays). A forgotten password is regained by `POST /auth/forgot-password` with the held e-mail: the product sends a one-time reset link (`<PUBLIC_BASE_URL>/?reset_token=...`) to that held address, never returns the token in its HTTP reply, and completes the reset only through `POST /auth/reset-password` with the token from the e-mailed link and the new password. Completing the reset sets the new password and ends every session of that account. The page consumes `?reset_token=...` and calls `POST /auth/reset-password`. An administrator closes an account with `POST /users/{user_id}/close`; the account is blocked and every session ends, while the records the person created are kept.

## Roles and who may do what

Every person signs in with an e-mail and password and holds one role. The role decides the screens, records and actions they get. The customer (tenant) always comes from the signed-in caller, never from the request body; another customer's record answers 404, never 403 and never the record.

| Role | May do |
|---|---|
| `office_manager` | Manage the tenant's users, owners, buildings, assets, contractors and covers, work orders (create, assign, move, close, cancel), stock (parts, stores, levels, issues, returns, adjustments), imports, budgets (draft, lock only when not the drafter, new versions, commitments), invoices (create, issue, cancel), reports, alerts/notifications, audit, QA, and corrections. |
| `reporting_manager` | View across the tenant, ask plain-language questions, read audit, lock a budget drafted by somebody else, and correct locked records (owners, buildings, work orders, covers, imported rows, invoices). Does not create registers or move work orders. |
| `technician` | Act only on work orders assigned to them: read them, attach photos/files, start/hold/resume/refuse/dispute their own steps, complete with a completion note and photo. |
| `contractor` | Sign-in is bound to one contractor company. Sees only work orders assigned to that contractor, its own contractor record and its own covers; may attach files/completion and act on its own assigned steps; sees notices addressed to it. |
| `owner` | Sign-in is bound to one owner company. Sees only its own company, buildings, work orders on those buildings, budgets for its buildings, invoices, monthly reports, notifications for its company and the audit of its own records. |

A role that decides over others is given only by a signed-in `office_manager`. Nobody approves, pays or releases what is their own while somebody else may: a budget drafted by one person can only be locked by a different `office_manager` or `reporting_manager`, and the refusal names `approved_by`; the record keeps the drafter and the approver. The same one-and-same-person guard covers work-order verification and closure (the person who completed the order) and invoice issue (the person who created the invoice): when another active `office_manager` exists the act is refused with 409 naming `approved_by`; when nobody else may, the act is done and the audit payload records `approval.same_person: true` as one and the same person. Cover approval (registering a cover) is done only by an `office_manager`, never by the contractor, and its audit payload records `approval.same_person` as true when no other active `office_manager` is available and false when a second manager exists.

### Who may correct locked records

`office_manager` and `reporting_manager` may correct entered values at any stage, including after a work order is closed, a budget is locked or an invoice is issued; every correction reply names these roles for a locked record. The old version is kept in `correction_versions` and the audit history shows before/after with who, when (in the users' time zone) and the reason. A correction to an issued invoice recomputes subtotal, VAT and total and regenerates the latest-version PDF and Excel documents; an invoice's `owner_id` and `building_id` may be corrected and a building correction carries the building's owner into the invoice, its totals and its documents; a work order's `building_id` may be corrected and carries the building's owner into every total, report and scope the order counts in; a correction to imported cost or budget rows feeds the budget comparison and drops a locked budget back to draft so it must be locked again; an assignee correction on a work order checks the contractor's required covers again, and a closed work order takes no new work but does accept these stated corrections. Making a record again with the same wrong value is not a correction because the reference is unique per customer.

## Strict rules worth knowing

- **Work orders**: states `open`, `assigned`, `in_progress`, `on_hold`, `completed`, `verified`, `closed`, `cancelled`, plus a `disputed` state while the office decides. Closing requires a completion note and at least one completion photo. A closed or cancelled order takes no new work or files. Cancellation/refusal/no-answer unwinds stock issued to the order. `no_answer` is allowed only after `WORK_ORDER_SILENCE_DAYS` measured in the users' time zone (`PLATFORM_TIME_ZONE`). The work order number is unique per customer.
- **Contractor covers**: the company's own required-cover list per contractor (kind, minimum sum, currency, insured name) is never built in. On the users' day the product reports in force, missing, expired, not yet valid, withdrawn, below the required sum, another currency or another name. A contractor whose required cover is not in force cannot be assigned a new work order. A withdrawn cover stops the right it gave from the stated day; old certificates and scans are kept.
- **Stock**: two or more stores per company; issues/returns/adjustments are one transaction with idempotency; returns are bounded by what was issued to that order and not already returned; low-stock notice is raised once when crossing the reorder point and again only after replenishment.
- **Imports and budgets**: CSV/XLSX cost and budget rows are read with persisted column mappings; the same file SHA-256 returns the existing batch once (`duplicate_file: true`); refused rows and rows left out (listed twice) are named with reasons and never stored. Budget versions lock only by a second person; a new version is created from a locked version or from an existing draft (naming the version it replaces, the old one stays immutable; the draft's drafter can start it); positions and budget-vs-actual are exact decimals per currency and never add across currencies; unallocated spend is shown apart. `GET /budgets` and `GET /imports/batches` list the customer's budget versions and imported batches so the page's pickers work after a reload and for a second manager.
- **Invoices**: VAT is `PLATFORM_TAX_RATE` applied to the whole line price on top of it, rounded half-up to 2 decimal places, held apart from seller earnings and shown as VAT on the invoice, in totals and exports. The invoice number is unique per customer. Cancelling creates a credit note returning the VAT and regenerates the invoice and credit note documents as latest versions. Invoice documents are valid PDF and Excel files; Excel cells typed by users are never written as formulas.
- **Notifications and e-mail**: notices are stored first (status `queued`), then delivered through the configured provider to held people/addresses only — never to a free address supplied in the request. A provider failure records `failed` with its reason and a timeout or dropped connection records `unsure`, both open for retry; the in-process worker retries open notices (queued, failed, unsure) without resending delivered ones and a restart keeps queued notices. `POST /notifications` stores the notice and answers at once with its `queued` state; the request never waits for the provider. Notifications cover work order assigned/completed/closed, contractor cover expiry/withdrawal, low stock, budget locked/overrun, invoice issued/cancelled, corrections and monthly report ready.
- **Monthly owner report**: one PDF and one Excel workbook covering only that owner's buildings, work orders, budget lines, invoices, stock issued to their work orders and contractor covers for work on their buildings. Figures missing from records are shown as a dash (—). The report is stored and e-mailed to the owner's held contact address.
- **Plain-language questions**: `POST /qa/ask` answers managers from the tenant's own structured records with sources cited, includes built-in trade arithmetic (areas, volumes, percentages, VAT at the platform rate) from values the manager gives, excludes uploaded workbooks from retrieval, and answers "I do not know" with askable topics when the records do not hold the answer. If `KIMI_API_KEY`/`MOONSHOT_API_KEY` is set the model is tried; otherwise answers are deterministic.
- **Audit**: every create, change, assignment, status move, correction, approval, cancellation and account action is written to a per-tenant hash chain (`audit_trail_entries`), with who, what, before/after, reason, resource type/id and time shown in the users' time zone. Nothing is deleted. `GET /audit/verify` walks the chain and names any changed, removed, inserted or cut-off entry; with `AUDIT_CHAIN_SECRET` kept outside the database, a chain rebuilt with database write access is found.
- **Pagination and files**: generated PDF/Excel documents are complete (long lines wrap/page rather than cut off); Arabic and other non-Latin text is drawn in its own script with contextual shaping and right-to-left direction in the PDF (embedded FreeMono TrueType font as a Type0/Identity-H composite font) and Excel sheets are right-to-left when the content is right-to-left; every uploaded file is kept as uploaded with SHA-256, size, duplicate and out-of-date flags shown on the decision screen.

## Tests

The whole suite runs with one command:

```sh
pytest -q
```

CI in `.github/workflows/ci.yml` installs `requirements.txt` with `factory_stamped/constraints.txt` and runs `pytest -q`. The test command takes no option that selects tests, names no test id and leaves no planned test file out.
