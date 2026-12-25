# Fleet101

Fleet101 is a fleet operations platform for a construction machine hire business in Sydney, Australia, used by the **owner** and the **renter** only — no drivers, no uploads. The owner keeps the register of hire machines (excavators in 3, 5, 8 and 10 tonne classes, road sweepers, bobcats, forklifts, plate and roller compactors, power generators), records machines going out and coming in with their rental time, tracks maintenance schedules and current locations, enters rental rates by hand in AUD, proposes rental contracts, raises invoices with Australian GST added on top of the price, records payments against invoices and raises credit notes. A chat assistant answers questions from the product's own records and cites the records it came from.

## What the product says plainly

* **Payments are only recorded; no money is moved by the product.** No card is charged and no bank transfer is made. The page, the invoice PDF, the payment replies and the notices say so where the person acts.
* **Chat answers only from the customer's own records** (and the product's general formulas: rental hours, daily/weekly quantities, GST and total) and cites the source records. When the records do not answer, or the chat provider is not configured or fails, it answers `I do not know` and lists what can be asked — never the nearest thing.
* **Corrections keep history.** The owner corrects a locked record with a reason; the old value and its history are kept, the same value re-entered is refused, and corrected values are recalculated where the record counted (an invoice correction cannot push the total below net payments; a corrected accepted contract needs a new renter acceptance and names the invoices raised from it; a corrected booking names the invoice raised from it).
* **One open booking per machine is intended.** The owner frees a machine by cancelling a scheduled hold before departure, or by checking it in (the machine becomes available again even before the booking is closed).
* **Overdue hires.** A hire on hire is overdue after its expected return plus `FLEET101_OVERDUE_GRACE_HOURS` (default 24). The owner's overdue-notice action is refused before that and raises one notice to the renter's held email.

## Sign-in and accounts

* Roles: **owner** and **renter** only. Passwords are hashed by the product's own sign-in block; sign-in returns an access token (carried as `Authorization: Bearer <access_token>`) and a refresh token.
* **Password limits: 12 to 128 characters.** A shorter or longer password is refused in words at both ends, wherever a password is set (registration, renter creation, change password, reset).
* A signed-in user changes their own password by giving the present one; that ends their other sessions.
* A forgotten password gets a one-time reset link sent to the held email address only; the token is never returned in a reply and works once.
* An owner can close a renter account (a block hold): the person can no longer sign in, and the customer's records are kept. The last owner cannot be closed.
* The renter role can never be granted by a renter; renter accounts are created by the owner.

## The first administrator

The first owner is **the email `FLEET101_FIRST_ADMIN_EMAIL` names**, never whoever signs up first. While that setting is unset or empty the product boots with no owner and `POST /auth/register` is refused with HTTP 403 naming the setting; `GET /auth/setup` reports `admin_configured: false` and `registration_open: false`. To name the first owner, set `FLEET101_FIRST_ADMIN_EMAIL` in the deploy environment (or `.env`) to that email, start the product, then register with that email at the page or `POST /auth/register`. No fixed token or password is written in code or files; `AUTH_SECRET` comes only from the deploy environment (at least 32 random characters with at least 8 different characters).

## Settings

All settings are read from the environment; nothing secret or monetary is written in code.

| Setting | Default / behaviour |
| --- | --- |
| `DATA_DIR` | **Required.** One persistent data folder. Holds the SQLite database (`fleet101.db`) when `DATABASE_URL` is unset, the notification block's notices and outbox, the vector search collections, and the audit waiting folder. |
| `DATABASE_URL` | Optional. SQLite file URL or PostgreSQL address. When unset the product derives `sqlite:///{DATA_DIR}/fleet101.db`. |
| `AUTH_SECRET` | **Required.** At least 32 random characters (at least 8 different characters). Signs access tokens; never has an in-code default. |
| `FLEET101_FIRST_ADMIN_EMAIL` | Optional; unset means no owner until set. The only email allowed to register as the first owner. |
| `FLEET101_TIMEZONE` | Default **`Australia/Sydney`**. Every rule depending on today (maintenance due/overdue, overdue hires, defaults for `as_of_date`) reads the day from this zone through `app/timeutil.py`. |
| `FLEET101_OVERDUE_GRACE_HOURS` | Default **`24`**. A hire is overdue after `expected_return_at` plus this many hours. |
| `PLATFORM_COUNTRY` | Read through `factory_stamped.money_settings.country()`; shown on invoice/credit PDFs and enforced on contract views (an Australian place of business is required naming the setting). |
| `PLATFORM_CURRENCY` | Read through `currency()`; Fleet101 prices in **AUD** (rate entry, contracts, invoicing, credits, payments, refunds and corrections refuse another currency naming the setting). Shown on invoice/credit PDFs and enforced on contract views. |
| `PLATFORM_TAX_RATE` | **Required for invoicing** (a fraction from 0 to 1; `0.10` is 10% GST). Read through `tax_rate()`; missing/invalid is answered with an error naming `PLATFORM_TAX_RATE`, never with an invented figure. |
| `EMAIL_PROVIDER` | `smtp`, `sendgrid` or `ses` (blank lets the email block choose from the keys/host below). |
| `SENDGRID_API_KEY` | SendGrid API key (provider `sendgrid`). |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | SMTP provider settings (a real provider uses STARTTLS on submission ports). |
| `AWS_REGION` | AWS SES region (provider `ses`). |
| `DEFAULT_FROM_EMAIL` | The sender address the email block and notification block use. |
| `KIMI_API_KEY` | Optional chat provider key (Moonshot/Kimi). When absent or the call fails, chat answers `I do not know` with `known: false` — never a 500 and never the nearest record. |

Do not commit a real `.env`; copy `.env.example` and fill the values in your deploy environment.

## Run with Docker

```sh
cp .env.example .env    # fill AUTH_SECRET, FLEET101_FIRST_ADMIN_EMAIL, PLATFORM_*, email settings
docker compose build
docker compose up -d
./scripts/healthcheck.sh   # exits 0 only when /health reports healthy with the database answering
```

`scripts/deploy.sh` checks the required environment, builds and starts the compose stack, waits with a time limit for `/health` to report healthy and exits non-zero otherwise. The image copies `factory_stamped/` and the whole of `vendor/store/`; it installs with `pip install -c factory_stamped/constraints.txt -r requirements.txt`, sets `DATA_DIR=/data`, exposes 8000 and runs `docker-entrypoint.sh` + `uvicorn app.main:app --host 0.0.0.0 --port 8000`. The entrypoint creates `DATA_DIR`, verifies `AUTH_SECRET` is set and warns when `FLEET101_FIRST_ADMIN_EMAIL` is unset (the product still boots with no owner).

`GET /health` answers `{"status": "healthy", "database": true}` only when the product's own store answers (the database block's health action); with an unreachable store setting it answers `{"status": "unhealthy", "database": false}`.

## How the product works (what is where)

* **Machines** — owner creates/changes/retires/soft-removes; `fleet_ref` is unique per tenant and refused by field; fixed machine classes and excavator sizes {3, 5, 8, 10}; a renter sees only machines named on their own contracts (anything else 404).
* **Locations** — written on departure (site), check-in (yard) or by the owner; a workshop move puts the machine in maintenance and blocks booking; the history is kept with who and when; corrections supersede with a reason; a renter sees locations only for machines on their own accepted (open) contract.
* **Maintenance** — schedules per machine with engine-hours and/or days intervals; due and overdue computed on read from the machine's recorded hour meter and the user's day; a service requires date and meter reading and restarts the schedule; corrections recalculate the next due date and meter.
* **Rates** — hand-entered effective-dated hourly/daily/weekly AUD rates per class; `(tenant, class, effective_from)` is unique for the active row; an entered row is never overwritten — a superseding row corrects it for the same date while the old row is marked. `GET /rates/current` returns the rate in force or, when none applies, HTTP 200 with `missing: true`, null figures and a message naming the class and date (it never guesses); pricing a contract or invoice with no rate in force refuses with HTTP 409 naming the class and date.
* **Contracts** — versioned; rates are resolved from the catalogue on `hire_start` and snapshotted per version; only the side that did not propose the current version can accept, refuse or counter; acceptance carries `seen_version` and a stale version is refused with the change shown; the other side's e-mail/phone open only once accepted and only for that contract; a contract keeps the rate it was made with.
* **Bookings** — scheduled hold → depart (departure time + handover meter, machine on hire, site location) → check-in (closing meter + return time required; rental hours = end minus start rounded half-up to 2 dp; machine available again, yard location) → close (locked: only owner corrections). Cancel is for scheduled holds before departure. Double presses are idempotent (same key/values count once; two open bookings on one machine are refused with how the record stands).
* **Invoices** — raised from a returned booking; an accepted contract covering the departure date supplies its snapshot rate and basis; a proposed contract covering it refuses until accepted; otherwise the catalogue rate in force applies (default basis hourly) and is refused when none is in force. Line basis: hourly = rental hours × hourly; daily = max(1, ceil(hours/24)) × daily; weekly = max(1, ceil(hours/168)) × weekly. Subtotal and GST (`PLATFORM_TAX_RATE` applied on top of the whole subtotal) are calculated with exact decimals via the formula block; GST is shown apart on the invoice, credit notes and PDF. `invoice_number` is unique per tenant. Cancel refuses while net payments exist; the documented order is: credit the unpaid remainder with its own GST line, refund recorded payments against that credit, then cancel (cancel raises no second credit for what is already credited). The PDF is written by the document block with the GST line, CANCELLED/CREDITED marks and the plain recorded-not-moved notice.
* **Payments, refunds, balances** — payments are recorded with date, amount, method (fixed set: cash, bank_transfer, cheque, card_recorded, other) and reference (unique per invoice); a payment never exceeds the outstanding balance (checked and written in one transaction); a refund is recorded against a credit note and never exceeds the credit's remaining total or net payments; balance = total − payments + refunds − credits (negative means owed back to the renter); payment corrections keep the old value and recompute without letting net payments exceed the invoice total.
* **Disputes** — raised by the renter on their own booking or the owner on a tenant booking; only the owner decides (`for_renter` / `for_owner`) with a reason; a `for_renter` decision on a booking with an invoice creates a linked credit note capped at the invoice total less existing credits; when the decider raised it, the record shows one and the same person did both.
* **History and audit** — every create, change, correction, close and decision writes a version row and a tamper-evident per-tenant audit entry (who, when, old/new value, reason); `GET /audit/verify` (owner only) walks the chain. History routes are viewer-scoped (another renter's record answers 404).
* **Notifications** — product events (`contract proposed/accepted/refused/countered/withdrawn/closed`, `invoice raised`, `payment recorded`, `refund recorded`, `booking overdue`, `machine due for service`) raise a notice per tenant and person in the notification block, stored before any send; the worker delivers open notices through the notification block's `send_open` using the address the product holds for that account (never an address from a request), retries failures without sending twice, shows `unsure` for a notice that may be out, and raises due-maintenance notices once per due cycle. Notices live under `DATA_DIR`, so a restart loses none. `POST /notifications/test` sends one notice to the signed-in person's own held email; `GET /notifications` lists each notice with its id and raised/sent/failed/unsure/read state; `POST /notifications/{id}/read` marks one read.
* **Chat** — `POST /chat/ask` searches the signed-in viewer's own vector-search collection (owner: whole tenant; renter: own records only, rebuilt from a viewer-scoped query when stale), sends the passages with a system prompt carrying the general formulas and citation/I-do-not-know rules through the chat block with `use_rag`, and returns `answer`, `sources` (only from the caller's own collection), `searched_by`, `search_note`, `known`. `POST /chat/reindex` rebuilds the caller's own collection.

## Tests

```sh
pip install -c factory_stamped/constraints.txt -r requirements.txt
python -m pytest
```

The suite starts an in-process TLS-capable local SMTP sink (aiosmtpd) so notifications and reset emails are observed as real deliveries, not mocked; it covers every route in the plan, including the prototype checks (page, health healthy/unhealthy, 401 on every protected route, 422 missing fields and fixed sets) and one chain per capability.
