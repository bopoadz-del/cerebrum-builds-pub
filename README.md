# HireDesk

HireDesk is a counter-and-workshop desk for tool hire shops in the UAE.  A shop
keeps its own customers, tools, bookings, hires, deposits, late fees, damage
and repairs; every shop is a separate business and never sees another shop's
records.  HireDesk records deposits and repayments and does not hold or move
money; the page, the PDFs and the messages say so in plain words.

## Run

### Docker

```sh
cp .env.example .env   # fill in the settings below
docker compose up --build
```

The image builds with `python:3.12-slim`, installs `requirements.txt` with
`factory_stamped/constraints.txt`, copies `factory_stamped/`, the whole of
`vendor/`, `app/`, `scripts/`, `tests/` and starts:

```sh
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The health route is `GET /health`; the desk page is `GET /`.

### Locally

```sh
pip install -c factory_stamped/constraints.txt -r requirements.txt
export DATA_DIR=./data AUTH_SECRET=... AUDIT_SECRET=...
./scripts/deploy.sh
```

`scripts/deploy.sh` runs `scripts/check_env.py` first and refuses to start when
`AUTH_SECRET` or `AUDIT_SECRET` is missing or short.

### Tests

```sh
python -m pytest
```

The whole suite runs with its own temporary `DATA_DIR` and secrets (see
`tests/conftest.py`); it starts no server.

## Deploy settings

| Setting | Meaning | Default / rule |
| --- | --- | --- |
| `DATA_DIR` | Folder of the SQLite database (`app.db`), stored uploads and the audit waiting folder. | `./data` locally; `/data` in the image. Honoured on every call. |
| `DATABASE_URL` | Optional SQLAlchemy URL for PostgreSQL instead of the SQLite file under `DATA_DIR`. | unset: SQLite under `DATA_DIR` |
| `AUTH_SECRET` | Signing secret for staff sign-in tokens (user_auth). Required, no default, 32+ random characters. | none: sign-in refuses until set |
| `AUDIT_SECRET` | HMAC secret of the audit hash chain, kept outside the database. Required. | none |
| `PLATFORM_COUNTRY` | ISO country used by `factory_stamped/money_settings.py`. | `AE` |
| `PLATFORM_CURRENCY` | ISO currency of every amount. | `AED` |
| `PLATFORM_TAX_RATE` | VAT as a fraction (0.05 is 5%). Charged on hire net and late-fee net only; never on the deposit or on damage. | `0.05` |
| `SHOP_TIMEZONE` | IANA timezone whose local day is "today" for every date rule and the counter board. | `Asia/Dubai` |
| `PLATFORM_PUBLIC_URL` | The product's own public address used in messages and links. | `http://localhost:8000` |
| `SHOP_OPEN_SETUP_CODE` | One-time code that lets a person open a new shop as its first manager. Empty, missing or a placeholder means no shop can be opened. | empty |
| `PLATFORM_ADMIN_EMAIL` | Address of the installation's first administrator. | empty: no first administrator |
| `PLATFORM_ADMIN_SETUP_CODE` | One-time code proving the first administrator. Empty, missing or a placeholder means no administrator can be claimed. | empty |
| `EMAIL_PROVIDER` | Mail provider: `sendgrid`, `ses` or `smtp`. | unset: mail notices fail with a reason and stay recorded |
| `SENDGRID_API_KEY` | SendGrid key when `EMAIL_PROVIDER=sendgrid`. | empty |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | SMTP server, port (STARTTLS), user and password when `EMAIL_PROVIDER=smtp`. | empty / 587 |
| `AWS_REGION` | Region for AWS SES. | empty |
| `DEFAULT_FROM_EMAIL` | Sender address of every message the product sends. | empty |

The product is started under the settings the plan names and no others.

### Naming the first administrator and generating setup codes

Set `PLATFORM_ADMIN_EMAIL` to the person's address and `PLATFORM_ADMIN_SETUP_CODE`
to a long random code (for example `python3 -c "import secrets; print(secrets.token_urlsafe(24))"`).
That person then posts the code with their email, name and password to
`POST /api/platform/administrators/claim`; a second claim is refused.  While
either setting is empty, missing or a placeholder (such as `changeme` or
`admin-setup-code`) there is no first administrator and the claim is refused;
this never prevents the product from booting.

Generate `SHOP_OPEN_SETUP_CODE` the same way (long and random).  Whoever opens a
new shop gives that code with the shop name and their own manager details to
`POST /api/shops/open` and becomes that shop's first manager.  No real code is
stored in the product's files.

### Passwords

Staff passwords are kept hashed and the bounds are minimum 10 characters, maximum 128.
The refusals quote: "The password must be between 10 and 128 characters long."
The same bounds (10 to 128 characters) are printed beside every control
on the page that sets a password (sign-in page text, shop opening, staff add,
change password, reset).  Changing your password ends your other sessions.  A
signed-in user who forgot the password can ask for a one-time reset link that
is sent only to the account address on file; a manager can also start a reset
for a member of their own shop.

### Mail and notices

Hand-out raises one customer notice (tool, return date, deposit recorded,
and the public link to the hire agreement) and stores it before answering; the
recipient is always the e-mail already held on the customer record.  Reset
notices go only to the account address.  With no provider configured the notice
is recorded as failed with the provider's reason, the hand-out is not blocked
and no route returns a bare server error.  A customer with no e-mail on record
is shown as having none and the hand-out still goes ahead.

### Money and tax

All money is exact decimal in the configured currency to the fils.  Booked days
are `(to_date - from_date).days + 1`.  VAT is rounded once, half up, on the
exact VAT amount of the hire net and of the late-fee net only.  No VAT is
charged on the deposit or on a deposit given back, and damage charges carry no
VAT.  The deposit is given back once only; anything over the deposit is shown
as owed and kept apart.  Corrections are append-only and only the last value of
a field counts everywhere; only the latest version of a document counts.

## Roles

* **Counter staff** — customers, bookings, deposit recorded, hand-out and return,
  waiver requests, reports and chat.
* **Workshop staff** — check returned tools, record the return condition with
  photos, write damage and its cost, add evidence, put a tool in and out of
  repair.
* **Shop manager** — everything counter and workshop staff may do, plus prices
  and deposits, approval of damage charges and waived late fees, staff accounts,
  retirement and lost close, owed write-off, and the shop's audit trail.

The shop manager cannot close the last manager.  Closed accounts cannot sign in
and their entered records keep their name.  A role that decides over others is
given only by someone who already holds it.
