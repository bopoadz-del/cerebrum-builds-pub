# CON101 — Concrete Pour Management for Site Teams

CON101 is a web platform for a concrete site team: site engineers, site supervisors, inspectors, quality engineers and site-team administrators. It covers inspection requests, pours, concrete and ambient temperatures, formwork removal clearances, cylinder sets and break results, non-conformances with photo evidence, e-mail alerts, a chained audit trail, CSV/PDF/Excel exports, and a question box that answers from the site team's own records with each record cited.

The product page is served at `GET /`; the health route is `GET /health`.

## Roles

The five roles are `site_engineer`, `site_supervisor`, `inspector`, `quality_engineer` and `administrator`.

- A site-team administrator may act in any of the five roles.
- "Another holder of the role" counts only active site-team members whose own role is that role; an administrator acting in a role is not a second holder. In a one-person team the inspection answer, pour sign-off, non-conformance close and removal sign-off are therefore `solo_actor` and pass, with `solo_actor` set true in the reply.
- A role that decides over others is given only by somebody who holds it; the last administrator of a site team is kept.
- Two site teams are kept apart: records of one are invisible to the other (404) and the active site team comes from the signed-in session, never from a request field.

## First administrator

The installation's first administrator is the person named by the deploy setting `FIRST_ADMIN_EMAIL`, never whoever signs up first. While no person is named there is none. That person must also prove the deployment with the one-time setup code in `FIRST_ADMIN_SETUP_CODE`.

- Set `FIRST_ADMIN_SETUP_CODE` to a long random value (16+ random characters; for example `openssl rand -hex 24`). No real code is stored in the product files.
- Empty, missing, short or default/placeholder values never count as proof.
- The setup code is asked for at `POST /api/auth/first-admin`, is refused when wrong, and makes one administrator only.
- Each site team has its own administrator from its first day: the installation administrator names and creates it (or opens the team with its own administrator), and is made a member of every team they open so they can switch to it.

## Passwords

Passwords are 12 to 128 characters everywhere they are set (first administrator, creating a person, reset, change). A too-short and a too-long password are refused in matching words. A signed-in person can change their own password from the page by giving the present one; this ends their other sessions. Wrong passwords in a row make the next try wait, in the same words whether or not the address has an account. A forgotten password is reset by a one-time link sent to the held address.

## Deploy settings

All settings are read from the environment (see `.env.example`):

| Setting | Purpose |
| --- | --- |
| `DATA_DIR` | Folder for product data, stored files and kept block state. Default `./data`. |
| `DATABASE_URL` | SQLite file or PostgreSQL address. Default `sqlite:///<DATA_DIR>/app.db`. |
| `SITE_TIMEZONE` | The site team's time zone for every date rule, overdue test and shown/exported time. Default **UTC**. |
| `PUBLIC_BASE_URL` | The product's own public address; links the product sends use only this address. Default `http://localhost:8000`. |
| `AUTH_SECRET` | Required sign-in signing secret, at least 32 random characters. No default: the product refuses to start without it. |
| `FIRST_ADMIN_EMAIL` | Names the installation's first administrator. |
| `FIRST_ADMIN_SETUP_CODE` | Long random one-time setup code used only at first-administrator creation. |
| `AUDIT_SECRET` | Optional secret kept outside the audit database to seal the audit chain. |
| `LOCAL_DRIVE_ROOT` | Root folder opened to the file hashing block. Default `DATA_DIR`. |
| `EMAIL_PROVIDER` | Outbound e-mail provider: `smtp`, `sendgrid` or `ses`. |
| `SENDGRID_API_KEY` | SendGrid API key when `EMAIL_PROVIDER=sendgrid`. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | SMTP server settings when `EMAIL_PROVIDER=smtp`. |
| `AWS_REGION` | AWS region when `EMAIL_PROVIDER=ses`; `boto3` takes its credentials from the standard AWS environment. |
| `DEFAULT_FROM_EMAIL` | The sender address for outbound e-mail. |
| `KIMI_API_KEY` / `MOONSHOT_API_KEY` | Optional language-model key for phrasing a question-box sentence over product-selected record passages; without it the product answers deterministically. |

Mail settings are the ones a real provider asks for. No outbound message waits for the mail service: each notice is stored before it is sent, the person gets their answer at once, delivery runs after the response, and an open notice is retried by dispatch without resending one that may already be out (`unsure`).

## How the product behaves

- **Pours**: a pour reference is unique within a site team (another team may use the same one). A pour is placed only after an inspection request for it was approved before placement began; the start time cannot precede the approval. It ends signed off by a supervisor other than the placer while another supervisor exists (otherwise `solo_actor`), or called off before placement with a reason. Closed pours take no new work, are shown as closed wherever listed, and may be corrected only by a quality engineer or administrator with a reason.
- **Inspection requests**: raised once, answered once by an inspector other than the raiser (or solo), approved or refused with a reason, or withdrawn by the raiser with a reason. A refused request is never reopened; a fresh request answers it. Requests still open past the pour's planned day in site time are overdue.
- **Temperature readings**: entered only for a placed pour, never dated in the future. Each pour may carry lowest/highest concrete temperature limits and an allowed excursion in minutes. A reading outside the limits is flagged at once and alerts the site engineer and quality engineer; a continuing outside run past the allowance is marked `beyond_allowance`. Readings are never deleted and carry no delete control; a wrong reading is corrected with a reason that keeps the earlier figure, also after sign-off, and a correction while signed off lapses the sign-off.
- **Cylinder tests**: one test row per break age; awaited/overdue are derived at read from the cast day plus break age in site time. A break result is entered once on or after the break age day and computes strength from load and diameter. A result below the specified strength fails and raises one non-conformance naming the pour and cylinder. Overdue tests are written off only by a quality engineer with a reason. Correcting a result keeps the earlier figure; lowering it below the specified strength raises at most one non-conformance and lapses any clearance resting on it.
- **Non-conformances**: raised against a same-team pour, inspection request or cylinder test, with what/where/when/who. Action is agreed by a quality engineer, then closed with the action taken, an active attached image (any image kind — gif, png or jpeg, sniffed from the bytes) and a closer other than the raiser while another quality person exists (otherwise solo), or accepted by a quality role with a written reason. Non-conformances are never deleted and carry no delete control; a closed one found open again is a new non-conformance naming the old reference.
- **Formwork**: a named part waits for clearance; one active clearance per part cites either a passing entered cylinder result or the pour's stated curing period (the curing period need not have elapsed, and a filled test id is ignored for curing-period evidence). A supervisor records one removal per part only from an active clearance; only a future `removed_at` is refused (no comparison is made with the clearance time or placement time). Removal sign-off is by the engineer who gave the clearance (or an administrator acting as that engineer), with `solo_actor` true when no other member holds the engineer role.
- **Evidence**: originals are kept as uploaded per site team, hashed with sha256, and their kind is sniffed from magic bytes only (never the filename or sender's claim). Safe images (jpeg/png/gif/webp) may be shown inline; every other kind is served as a download with the browser told not to guess (`X-Content-Type-Options: nosniff`). Every decider sees the file with its owning record, uploader, upload time, sha256, and any oddity flags. Evidence photos carry **no expiry**; the only odd flags are `used_before` (the same sha256 already appears on another record of the team) and `out_of_date` (`uploaded_at` is later than the event the file evidences). Withdrawal by a quality engineer or administrator with a reason keeps the original and stops the file counting as an active close-out photo.
- **Corrections**: every typed value has a reason-bearing correction on the record's own page, while open and after it is locked; the earlier value and who corrected it stay in history, repeated corrections are allowed and the last figure counts everywhere (lists, totals, exports). A closed pour, a decided inspection request and a closed/accepted non-conformance may be corrected only by a quality engineer or administrator. Correcting a value that a sign-off or clearance rested on lapses that decision until it is given again.
- **Audit**: every state change, answer, refusal, close-out, correction and withdrawal goes on a per-site-team hash chain in the product's own database; a quality engineer or administrator can verify the chain (violations named) and read each record's history on demand, after a restart too.
- **Exports**: CSV, PDF and Excel of the pour register, inspection requests, cylinder tests or non-conformances for a chosen period and area/state/reference filters, in site time, closed records shown as closed, corrected values used, formula-triggering text escaped in CSV and kept as text in Excel, only the signed-in person's own site team. Files come whole with a sha256.
- **Question box**: answers in English only from the signed-in site team's own records, citing each record reference, or says "I do not know" and what can be asked; never offers the nearest record instead. Built-in concrete arithmetic (rectangular/cylindrical volume, cylinder strength from load and diameter, days between dates) is shown as the product's own calculation, not a record.

## Run and test

Tests are run from the product root with:

```
pytest -q
```

The same command is the single run step in `.github/workflows/ci.yml`.

To deploy with Docker:

```
cp .env.example .env   # fill AUTH_SECRET, FIRST_ADMIN_EMAIL and a long random FIRST_ADMIN_SETUP_CODE
./deploy.sh
```

`deploy.sh` checks the required deploy settings, builds the image, starts compose and waits for `/health`.

## Health

`GET /health` asks the database block whether the store answers. It answers healthy only when the store answers (HTTP 200, `healthy: true`); with an unreachable store it answers unhealthy (HTTP 503, `healthy: false`). The product still starts so the health route can report it.

## Files in the product

- `app/` — FastAPI application, routes, services, block adapters, page template and static script/styles.
- `factory_stamped/` and `vendor/store/` — the Factory's stamped files and the Store blocks copied whole, never edited.
- `Dockerfile`, `docker-compose.yml`, `deploy.sh`, `.env.example`, `requirements.txt` — deployment.
- `tests/` — the product's own workflow and rule tests.
