# HireDesk

Tool-hire desk for Australian hire shops: customers (name, phone, ID photo), tools (number, daily price, deposit,
photo, state), bookings by day, the deposit, condition at hand out and at return with photos, repairs, late days,
damage, settlement, GST at 10% shown as its own line, hire agreement and return receipt PDFs, a monthly spreadsheet,
an append-only audit trail, outbound notices and a shop assistant that answers by rule from the shop's own records.

Start it with `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000` (the Dockerfile does this), or with
`docker compose up` after `scripts/deploy.sh`. The page is `GET /`; health is `GET /health`.

## Settings the product reads

Every setting comes from the deploy environment. `.env.example` lists them all with blank secrets.

| Setting | What it is |
| --- | --- |
| `DATA_DIR` | The folder the product keeps its store (`hiredesk.db`), its files and its audit waiting file in. In the image it is `/data`. |
| `AUTH_SECRET` | The sign-in signing secret: 32 random characters or more. There is no default. Changing it ends every access token. |
| `INSTALL_ADMIN_EMAIL` | The e-mail of the installation's first administrator. Whoever that is, and nobody else, may open the first shop. While it is unset there is no first administrator and bootstrap is refused. |
| `INSTALL_ADMIN_SETUP_CODE` | The one-time setup code that proves that person: make it long and random (16 characters or more). It is compared in constant time, works once, and an empty or missing value refuses bootstrap. |
| `PLATFORM_BASE_URL` | The product's own address, used for the links in messages. Links never come from the request that caused them. |
| `PLATFORM_TIMEZONE` | The shop's time zone for today, late days, late hire days and the monthly report. Default: `Australia/Sydney`. An explicitly empty or unknown zone is refused, naming the setting. |
| `PLATFORM_COUNTRY`, `PLATFORM_CURRENCY`, `PLATFORM_TAX_RATE` | Money settings read through `factory_stamped/money_settings.py`. Unset: `AU`, `AUD`, `0.10` (10% GST, added on top and shown apart). An explicitly empty or malformed value is refused, naming the setting, never replaced by a figure. |
| `SMTP_URL` | The mail server: `smtp://host:port`, `smtps://host:port` or `smtp+starttls://host:port`. Without it a notice stays stored and open. |
| `SMTP_USER`, `SMTP_PASS` | The mail account. Used in the `SMTP_URL` credentials when the URL carries none. |
| `MAIL_FROM` | The address the product writes its messages from. |
| `KIMI_API_KEY`, `MOONSHOT_API_KEY` | Optional. When one is set the shop assistant rewords its rule-built answer through the chat block; the rows, figures and citations stay the product's own. |

## Naming the first administrator

1. Set `INSTALL_ADMIN_EMAIL` to the person's e-mail and `INSTALL_ADMIN_SETUP_CODE` to a long random code.
2. That person opens `GET /` and fills **Open shop**: shop name, their name, their e-mail, a password and the setup code.
3. The shop is opened with them as its first shop manager and installation administrator. The code works once: a
   second call is refused. Without both settings bootstrap is refused and no first administrator exists.

A shop's first manager opens the shop with themselves (or the installation administrator names an existing account's
e-mail), so no shop is left with nobody who can let its people in. A person opens another shop from the page's Shops
panel.

## Passwords and sign-in

Passwords are 10 to 128 characters wherever one is set (bootstrap, adding staff, changing a password, resetting a
password). A password that is too long is refused in words like one that is too short. Sign-in gives a short access
token and a single-use refresh token (also set as an HttpOnly cookie). Wrong passwords in a row make the next try wait,
in the same words whether or not the e-mail has an account. A signed-in person changes their own password by giving the
present one, which ends every other session of theirs. "Forgot password" e-mails a single-use reset link to the address
the product holds. A shop manager closes the account of a person who has left: their sessions end and the records they
made keep their name.

## Roles

- **counter** — customers, bookings, taking the deposit, handing out, taking back, settling, the monthly report.
- **workshop** — checking returned tools, writing damage and its cost, revising it, putting a tool in and out of repair.
- **manager** (shop manager) — everything counter and workshop staff do, plus daily price and deposit, approving a
  damage charge (never one they wrote themselves), waiving a late fee, out of use, corrections of values entered by
  others, closing staff accounts, the audit trail and notifications.

Each shop is a separate tenant: every read and write is scoped to the caller's shop from the signed-in identity, and a
record of another shop answers 404.

## Money

Amounts are exact to the cent. A hire's charge is its daily price times the days from `from_date` to `to_date`
inclusive. GST is charged on top of the hire charge, the late fee and the approved damage, shown as its own line and
held apart. Late days are the days after the booked `to_date` up to and including the day the tool came back, each at
the booking's daily price. At settlement the late fee and the approved damage are taken from the deposit and the rest is
given back; the GST on each is added on top, shown as its own line and held apart, and is never taken from the deposit.
When the charges come to more than the deposit, the deposit is used up and the shortfall is
recorded as owed by the customer and the hire still ends. Money is recorded, not moved: no payment is taken by the
product, and the page and documents say so.

## Blocks

The product is built on the Store blocks `database`, `user_auth`, `multi_tenant_rbac`, `audit`, `notification`,
`governance_gate`, `document_writer`, `storage`, `config` and `chat`, from this product's own copy under
`vendor/store/` through `factory_stamped/store_blocks.py`.

## Tests

```
pip install -c factory_stamped/constraints.txt -r requirements.txt
pytest -q
```

The suite sets its own settings (a temporary `DATA_DIR`, `AUTH_SECRET`, `INSTALL_ADMIN_EMAIL`,
`INSTALL_ADMIN_SETUP_CODE`) before it imports the app, so `pytest -q` passes without any secret in the files.
