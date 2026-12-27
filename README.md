# CON101

CON101 is a web platform a concrete contractor's site teams run their pours on: pours, inspection requests, concrete and ambient temperature readings, formwork removal requests, cylinder sets and breaks, non-conformances with evidence, a kept correction history, role-specific work registers, e-mail notices and an "Ask CON101" question route over the product's own records.

> The three attached files the user asked us to follow exactly were not received with the message. The rules implemented here come from the six scopes stated in words (inspection requests, pours, temperatures, formwork removal, cylinder tests, non-conformances) and should be checked once those files are supplied.

## No outside systems

CON101 connects to no outside system and no third-party connector: there is no accounting, ERP, document-management, messaging or other external-system integration, and no data is exchanged with another product. Its only outbound message path is its own built-in e-mail notice, sent through the mail server this deployment configures; the other channel names in the notification module's fixed preference set are not connected to any service by the product. Chat answers are built from the product's own matched records and its own wording, with no external AI, document system or uploaded document used. No money changes hands in CON101.

## Deployment settings

All settings are read lazily from the process environment on every call, never frozen at import.

| Setting | Default | Purpose |
|---|---|---|
| `DATA_DIR` | required for a usable store | The one data-folder setting. A SQLite database is kept at `DATA_DIR/app.db` unless `DATABASE_URL` is set; block state kept under `DATA_DIR` (storage, notices, governance, audit) also lives here. |
| `DATABASE_URL` | derived under current `DATA_DIR` | Optional explicit SQLAlchemy/SQLite/PostgreSQL address. |
| `AUTH_SECRET` | **none; required** | Signing secret for access tokens and stored authenticator secrets. At least 32 characters and 8 distinct characters. There is no default. |
| `TIME_ZONE` | `UTC` | IANA time zone the users are in; every "today"/future/day-count rule reads it through one place. |
| `PUBLIC_BASE_URL` | required for reset links | The product's own public address. Password reset links are built from it, with the token in the URL fragment (`/#reset=<token>`) so it never reaches the server on page load. |
| `PLATFORM_ADMIN_EMAIL` | **required; no default** | Names the installation's first administrator. Set it to the e-mail that calls `POST /api/auth/register-first-admin` once; only that e-mail can do so. Empty leaves no installation first administrator and bootstrap is refused; `scripts/check_env.py` reports an empty value as an error so a deployer is told to set it. |
| `NOTIFY_CHANNEL` | `smtp` | Channel used for notices: `smtp`, `email`, `webhook` or `slack`. An invalid value is refused with an error naming `NOTIFY_CHANNEL` (never silently defaulted). User creation switches this channel on with the user's stored e-mail. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `DEFAULT_FROM_EMAIL` | host empty, port 587, sender `con101@localhost` | SMTP transport used by the notification block's `smtp` channel. |
| `SMTP_URL` | built from the SMTP names when unset | Explicit `smtp://`, `smtps://` or `smtp+starttls://` URL, optionally with `?from=`. |
| `CHAT_TIMEOUT_SECONDS` | `5` | Upper bound on the optional chat model call; timeout or provider failure falls back to the product's own wording. An invalid value is refused with an error naming `CHAT_TIMEOUT_SECONDS` (never silently defaulted). |
| `EMAIL_PROVIDER`, `SENDGRID_API_KEY`, `AWS_REGION` | unset | Optional mail-transport selection for the pulled email block's own sender instead of the notification block's SMTP path. When set, notices are delivered through the pulled email block and the delivery outcome is kept beside the notice; when unset, the notification block's SMTP path is used. An unknown `EMAIL_PROVIDER` is refused naming the setting. |

`python scripts/check_env.py` validates the deployment settings, including a non-empty `PLATFORM_ADMIN_EMAIL`, a valid `TIME_ZONE`, `AUTH_SECRET`, `PUBLIC_BASE_URL`, coherent SMTP names, `NOTIFY_CHANNEL` and `CHAT_TIMEOUT_SECONDS`. `scripts/deploy.sh` validates them, builds the image and runs it with `DATA_DIR` mounted and the provider settings passed through.

## Run

```sh
docker build -t con101:latest .
docker run --rm -p 8000:8000 \
  -e DATA_DIR=/data -v "$PWD/data:/data" \
  -e AUTH_SECRET='<32+ random characters>' \
  -e TIME_ZONE=UTC \
  -e PUBLIC_BASE_URL=http://localhost:8000 \
  -e PLATFORM_ADMIN_EMAIL=admin@example.com \
  -e NOTIFY_CHANNEL=smtp -e SMTP_HOST=127.0.0.1 -e SMTP_PORT=587 \
  -e DEFAULT_FROM_EMAIL=no-reply@example.com \
  con101:latest
```

The image runs `uvicorn app.main:app --host 0.0.0.0 --port 8000` and exposes `GET /` (the page) and `GET /api/health`.

Then create the installation's first administrator once with `POST /api/auth/register-first-admin` using the e-mail in `PLATFORM_ADMIN_EMAIL`, and sign in at the page.

## Test

```sh
python -m pytest -q
```

`pytest.ini` sets `testpaths = tests`, so the planned CON101 suite runs and vendor block tests are never collected. The suite starts an in-process local SMTP receiving end with STARTTLS and never starts a server.

## Stated product facts

- Password length: **12 to 128 characters**, refused with words wherever a password is set.
- Access token lifetime: **15 minutes** (`expires_in` 900). Session/refresh period: **30 days**. Refresh tokens are one-time; a reused token ends the session.
- Password reset links are single use and carry the token only in the URL fragment of the `PUBLIC_BASE_URL` link. The page reads `location.hash` and never sends the token on page load.
- Concrete temperature range: **-5 to 60 degrees C**. Ambient temperature range: **-40 to 60 degrees C**. Figures are checked through the pulled `pint_validation` block for syntactic, dimensional and the stated caller range only; no empirical site rule of thumb is added.
- Temperature default time zone: `UTC` unless `TIME_ZONE` names another zone.
- Password reset and account closing never delete a person's records; records stay attributed to them. Closing an account blocks sign-in and ends its sessions.
- **No role is gated on e-mail confirmation.**
- A non-conformance of kind **`strength` requires a photograph** before close-out (`PHOTO_REQUIRED_KINDS = ('strength')`).
- No money changes hands and no country or currency was stated, so there is no money capability and no locale.

### Role matrix

| Role | Rights |
|---|---|
| `owner` (the customer's administrator; the installation administrator is the first customer's owner) | Holds **every permission of its customer**: users/roles/account closure, opening a new customer with its own first owner, all record work, eligible decider, locked corrections. |
| `site_engineer` | Open/list/read pours; move pours and record placement; call off pours before placement; close pours when all conditions hold; delete childless pours; raise inspection requests; record temperature readings; raise removal requests and complete approved removals after curing; cast cylinder sets; record breaks and not-tested marks; raise non-conformances; correct unlocked records; view own work register; ask. |
| `inspector` | Read records; decide inspection requests other than their own; take back an inspection pass (eligible decider); raise non-conformances; decide not-a-non-conformance; correct unlocked records; view own work register; ask. |
| `quality_manager` | Read records; decide inspections; approve/take back removals; approve/take back close-outs; raise non-conformances; decide not-a-non-conformance; correct unlocked and locked records (with owner); view own work register; ask. |

- The owner holds every permission of its customer.
- **Unlocked corrections** are allowed to the owner, quality manager, the member who entered/raised the record, or any role that may create that record type.
- **Locked (closed or called-off) corrections** are allowed only to the **owner or quality manager**, and a refusal names those roles.
- **Single-member same-person fallback**: while the customer holds another eligible decider, the raiser cannot decide their own inspection, removal, close-out or not-a-non-conformance. Where there is nobody else who may decide, the decision is allowed and recorded with `same_person_decision = true` (and in history for close-out).
- Two customers are kept apart on every route: a record of another customer answers **404**, never 403, and the customer is taken from the signed-in caller, never the request body.
- The first administrator of the installation is the person `PLATFORM_ADMIN_EMAIL` names, never whoever signs up first. Each customer has an administrator from its first day.

## Record lifecycle and retention

- Pour stages: `planned → inspection_requested → inspection_passed → placed → curing → formwork_removed → closed`, or `called_off` before placement with reason and person. Concrete counts as placed in `placed`, `curing` and `formwork_removed`.
- A pour reference is unique per customer (naming the `reference` field); another customer may reuse it.
- Placement is written once after a valid passed inspection on that pour; changing it later is a correction. Taking back an inspection pass marks it invalid and blocks placement/closure until a new pass, and never moves the pour backward.
- A pour closes only when every inspection request is passed and still valid, every non-conformance is ended closed or not-a-non-conformance and not awaiting reapproval, every cylinder set has every cylinder broken or marked not tested, and the stage is `formwork_removed`.
- A cylinder set may be cast with `cast_date` earlier than the recorded placement date; only a future casting day is refused. Due days are derived from `cast_date` in the users' time zone.
- A break result is never overwritten: a correction inserts a new result naming the replaced break and who recorded it; the earlier value stays in history and stops counting. A break below required strength raises a `strength` non-conformance.
- Non-conformances: a photograph or document is stored as uploaded through the pulled storage block, with SHA-256 hash, owner, filename and upload time; the decision view reports when the same hash is already used on another non-conformance of the customer.
- **Only pours can be deleted, and only while childless** (no inspection request, removal request, cylinder set or non-conformance rests on them). Inspections, readings, removal requests, cylinder sets, breaks, non-conformances and history are retained by design and have no delete route.

## Notifications

- Notices are stored first by the pulled `notification` block, then sent in the background over the channel the person switched on (default from `NOTIFY_CHANNEL`), to the stored e-mail address held on the user record — never an address from a request. When `EMAIL_PROVIDER` is set, the stored notice is delivered through the pulled `email` block's own sender instead, and its sent/failed outcome is kept beside the notice.
- Open notices are retried by `POST /api/notifications/send-open`. A notice that may already be out is shown as unsure and is not sent twice.
- Event notices are raised for an inspection refused, a removal request waiting, a break below required strength, a non-conformance raised or closed, and password resets; administrators may send a notice to a stored user id.
- Every notice says in words what happened and what to do; reset links use `PUBLIC_BASE_URL` with the token in the fragment.

## Ask CON101

- Answers only from the signed-in person's customer records (pours, inspections, temperature readings, removals, cylinder breaks, non-conformances), with citations naming the pour and record.
- With no matching record it answers **"I do not know"** with the list of questions it can answer and does not call the model.
- Also answers general arithmetic, unit conversions and day counts through the pulled `formula_executor` block (`arithmetic_step`, `calendar_date_step`, `pe_unit_convert` only). No concrete-specific rule of thumb, cost or enterprise formula is added, and no uploaded documents are read.

## Blocks used

Pulled Store blocks under `vendor/store/` (unchanged): `database`, `transaction_state_machine` (discipline adapted in `app/services/pour_stage.py`), `governance_gate`, `pint_validation`, `storage`, `user_auth`, `multi_tenant_rbac`, `notification`, `email` (only when `EMAIL_PROVIDER` selects its own sender), `audit`, `chat` and `formula_executor`.
