# Handy

Handy is a home-services marketplace for Dubai. Customers in Dubai post jobs for plumbing, delivery driving, painting and carpentry; contractors bid on open jobs; the customer awards one bid. A contractor's trade certificates must be checked and approved by a platform admin before that contractor can be awarded a job. When a bid is awarded, the agreed AED amount, the platform fee (5%) and VAT (5% on the whole job price) are frozen into an immutable hold. The customer marks the job done and the hold is released as three separate ledger lines — contractor net, platform fee and government VAT. Everything is in AED, jobs, bids and invoices export to CSV and PDF, and every change is kept in a hash-chained audit trail naming who changed what.

## Roles

- **Customer** — post, edit and remove their own jobs, see bids on them, award one bid, mark the job done, release the payment, cancel or close their job, see their own invoices and exports.
- **Contractor** — upload certificates and licence documents, bid on open jobs, edit or withdraw an active bid, start the awarded job, see their own bids, payouts, invoices and exports.
- **Platform admin** — review and approve or reject certificates (and revoke an approval with a reason), see all jobs, bids, payments, ledger lines, notifications and the audit trail, verify the audit chain, run exports, correct non-money job values and issue corrected invoice versions. An admin cannot award a bid on a customer's behalf.

The first user created on an empty store may claim any roles, including platform admin. After that, an unauthenticated signup asking for the admin role is refused with a named reason; only an existing admin may create admin users through `POST /v1/admin/users`.

## Password rule

Passwords must be at least **8 characters** long wherever one is set (signup, admin user creation and password change). A signed-in user can change their own password from the page by giving the present password.

## Money rules

- All money is exact Decimal AED; no floating point is used in calculation.
- VAT is charged on the **whole job price**, not on the platform fee, and is recorded as a separate government liability ledger line. When the customer states the price is tax-inclusive, VAT is the portion inside the whole price.
- The platform fee is computed on the job price and booked to its own ledger line, never merged into VAT.
- Rounding: **ROUND_HALF_UP to the fils (2 decimal places)**, stated on every invoice and exported row.
- Bad money (non-AED currency, unparseable value, negative, zero where a positive amount is required, more than two decimal places, out-of-bounds) is refused with a named 422 reason.
- Partial release is **not exposed** at pilot level. Only full release on a marked-done job and full cancellation refund are offered.
- The money rates and currency come only from the deploy settings through `factory_stamped/money_settings.py`; a missing setting is answered with an error naming the setting, never with a figure.

## Deploy settings

The application code reads exactly these settings (and no others):

| Setting | Meaning | Default |
|---|---|---|
| `HANDY_DATA_DIR` | Folder holding the SQLite store (`handy.sqlite3`) | `./data` |
| `HANDY_TIMEZONE` | Time zone every date rule reads today's day from (preferred date, export dates) | `Asia/Dubai` |
| `HANDY_SECRET_KEY` | Required signing key for bearer access tokens; no default; absent → 503 naming `HANDY_SECRET_KEY` | none |
| `HANDY_EMAIL_FROM` | Sender address for outbound email; absent → send fails naming `HANDY_EMAIL_FROM` | none |
| `SMTP_URL` | SMTP server URL (`smtp://host:port` or `smtps://...`); absent → send fails naming `SMTP_URL` | none |
| `SMTP_PASS` | SMTP password / auth secret; absent → send fails naming `SMTP_PASS` | none |
| `PLATFORM_COUNTRY` | Two-letter country code | `AE` from `factory_stamped/declared_locale.json` |
| `PLATFORM_CURRENCY` | Three-letter currency code (AED) | `AED` from `factory_stamped/declared_locale.json` |
| `PLATFORM_TAX_RATE` | VAT rate as a fraction (0.05 is 5%) | none — operator sets it |
| `PLATFORM_RATE_PLATFORM_FEE` | Platform fee rate as a fraction (0.05 is 5%) | none — operator sets it |

The deployment scripts (`scripts/entrypoint.sh`, `scripts/deploy.sh`) also read these
script-only settings; the application code itself never reads them:

| Setting | Meaning | Default |
|---|---|---|
| `HANDY_PORT` | Port uvicorn listens on inside the container / port published by `deploy.sh` | `8000` |
| `HANDY_DATA_HOST_DIR` | Host folder `deploy.sh` mounts into the container at `/data` | `./handy-data` |
| `HANDY_IMAGE` | Docker image tag `deploy.sh` builds and runs | `handy:local` |
| `HANDY_CONTAINER` | Docker container name `deploy.sh` uses | `handy_pilot` |

No sign-in secret, token or password is written in the product's code or files.

## Run locally

```
python -m venv .venv && . .venv/bin/activate
pip install -c factory_stamped/constraints.txt -r requirements.txt
export HANDY_DATA_DIR=./data
export HANDY_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export PLATFORM_TAX_RATE=0.05
export PLATFORM_RATE_PLATFORM_FEE=0.05
sh scripts/entrypoint.sh
```

The page is served at `/`, the health route at `/health` (healthy only when the store under `HANDY_DATA_DIR` answers), and the API under `/v1/...`. Every route other than `GET /health`, `GET /`, `POST /v1/auth/signup` and `POST /v1/auth/signin` requires `Authorization: Bearer <access_token>` from sign-in.

To try the page quickly, the first signup on an empty store may tick any roles (including platform admin).

## Test

```
python -m pytest
```

This runs the whole suite (health, money and full workflow tests) on a temporary `HANDY_DATA_DIR`; no test selection option is used.

## Deploy (Docker)

```
DOCKER_BUILDKIT=1 docker build -t handy:local .
docker run -d --name handy_pilot -p 8000:8000 -v "$PWD/handy-data:/data" \
  -e HANDY_SECRET_KEY="<random secret>" \
  -e PLATFORM_TAX_RATE=0.05 -e PLATFORM_RATE_PLATFORM_FEE=0.05 \
  -e HANDY_EMAIL_FROM=no-reply@handy.example \
  -e SMTP_URL=smtp://smtp.example:587 -e SMTP_PASS="<smtp password>" \
  handy:local
```

or let `scripts/deploy.sh` build, start the container with the required deploy settings and a mounted data folder, and wait for the health route to answer.

The container's entrypoint is `sh scripts/entrypoint.sh`; it initialises the SQLite schema under `HANDY_DATA_DIR` and starts `uvicorn app.main:app` on port 8000.

## Notes

- `POST /v1/answers` answers from Handy's own records (jobs, bids, holds, ledger lines, certificates) and its built-in fee/VAT/net formulas, citing record ids; it calls no outside system and uses no uploaded documents.
- An optional `Idempotency-Key` request header on award, release and cancel makes a repeated money action return the original result and book once.
