"""SQLite persistence under HANDY_DATA_DIR.

Each call opens the database file under the current data-folder setting, so the
store setting is always used and never cached away.  Tables are created on
first use; a store that cannot be reached raises StoreUnavailable.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_roles (
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    PRIMARY KEY (user_id, role)
);
CREATE TABLE IF NOT EXISTS parties (
    profile_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, role)
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    customer_profile_id TEXT NOT NULL,
    trade_category TEXT NOT NULL,
    description TEXT NOT NULL,
    location_text TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    preferred_date TEXT NOT NULL,
    budget_aed TEXT NOT NULL,
    currency TEXT NOT NULL,
    tax_inclusive INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    agreed_price_aed TEXT,
    fee_aed TEXT,
    vat_aed TEXT,
    contractor_net_aed TEXT,
    awarded_bid_id TEXT,
    awarded_contractor_profile_id TEXT,
    started_at TEXT,
    marked_done_at TEXT,
    completion_note TEXT,
    closed_at TEXT,
    cancel_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bids (
    bid_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    contractor_profile_id TEXT NOT NULL,
    amount_aed TEXT NOT NULL,
    currency TEXT NOT NULL,
    duration_days INTEGER NOT NULL,
    note TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS certificates (
    certificate_id TEXT PRIMARY KEY,
    contractor_profile_id TEXT NOT NULL,
    trade_category TEXT NOT NULL,
    certificate_type TEXT NOT NULL,
    certificate_number TEXT NOT NULL,
    expires_on TEXT NOT NULL,
    status TEXT NOT NULL,
    document_sha256 TEXT NOT NULL,
    document_text TEXT,
    document_filename TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    reviewed_by_user_id TEXT,
    reviewed_at TEXT,
    reason TEXT,
    revoked_by_user_id TEXT,
    revoked_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS holds (
    hold_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE,
    agreed_price_aed TEXT NOT NULL,
    fee_aed TEXT NOT NULL,
    vat_aed TEXT NOT NULL,
    contractor_net_aed TEXT NOT NULL,
    hold_total_aed TEXT NOT NULL,
    currency TEXT NOT NULL,
    tax_inclusive INTEGER NOT NULL,
    rounding_rule TEXT NOT NULL,
    fee_rate TEXT NOT NULL,
    tax_rate TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger (
    entry_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    hold_id TEXT,
    contractor_profile_id TEXT,
    entry_type TEXT NOT NULL,
    amount_aed TEXT NOT NULL,
    currency TEXT NOT NULL,
    actor_user_id TEXT,
    created_at TEXT NOT NULL,
    entry_group TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    agreed_price_aed TEXT NOT NULL,
    fee_aed TEXT NOT NULL,
    vat_aed TEXT NOT NULL,
    contractor_net_aed TEXT NOT NULL,
    currency TEXT NOT NULL,
    customer_profile_id TEXT,
    customer_name TEXT,
    contractor_profile_id TEXT,
    contractor_name TEXT,
    hold_id TEXT,
    previous_invoice_id TEXT,
    reason TEXT,
    rounding_rule TEXT,
    tax_inclusive INTEGER,
    issued_at TEXT NOT NULL,
    issued_by_user_id TEXT,
    UNIQUE (job_id, version)
);
CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY,
    to_user_id TEXT,
    to_email TEXT,
    channel TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT,
    event TEXT,
    status TEXT NOT NULL,
    sent INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    message_id TEXT,
    error TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    audit_id INTEGER PRIMARY KEY,
    actor_user_id TEXT,
    actor_email TEXT,
    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    before_json TEXT,
    after_json TEXT,
    created_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS governance_approvals (
    contractor_profile_id TEXT NOT NULL,
    trade_category TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_by_profile_id TEXT,
    approved_by_user_id TEXT,
    approved_by_profile_id TEXT,
    reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (contractor_profile_id, trade_category)
);
CREATE TABLE IF NOT EXISTS idempotency (
    user_id TEXT NOT NULL,
    idem_key TEXT NOT NULL,
    path TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, idem_key, path)
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_bids_job ON bids(job_id);
CREATE INDEX IF NOT EXISTS idx_ledger_job ON ledger(job_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit(action);
"""


class StoreUnavailable(RuntimeError):
    """The store under HANDY_DATA_DIR cannot be opened or queried."""


def db_file() -> str:
    directory = config.data_dir()
    return str(directory / "handy.sqlite3")


def _open() -> sqlite3.Connection:
    directory = config.data_dir()
    try:
        if directory.exists() and not directory.is_dir():
            raise StoreUnavailable(f"store path {directory} is not a directory")
        directory.mkdir(parents=True, exist_ok=True)
    except StoreUnavailable:
        raise
    except OSError as exc:
        raise StoreUnavailable(f"store directory {directory} cannot be created: {exc}")
    path = directory / "handy.sqlite3"
    if path.exists() and path.is_dir():
        raise StoreUnavailable(f"store file {path} is a directory")
    try:
        conn = sqlite3.connect(str(path), timeout=20.0)
    except sqlite3.Error as exc:
        raise StoreUnavailable(f"store {path} cannot be opened: {exc}")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        _migrate(conn)
    except sqlite3.Error as exc:
        conn.close()
        raise StoreUnavailable(f"store {path} cannot be initialised: {exc}")
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after an older store was created."""
    additions = {
        "invoices": [
            ("customer_profile_id", "TEXT"),
            ("customer_name", "TEXT"),
            ("contractor_profile_id", "TEXT"),
            ("contractor_name", "TEXT"),
        ],
    }
    for table, columns in additions.items():
        present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in columns:
            if name not in present:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


@contextmanager
def transaction():
    conn = _open()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def init_schema() -> None:
    """Create the schema under the current HANDY_DATA_DIR (used at boot)."""
    conn = _open()
    try:
        conn.commit()
    finally:
        conn.close()


def probe() -> dict:
    """Open the store under HANDY_DATA_DIR and run a real query."""
    conn = _open()
    try:
        row = conn.execute("SELECT 1 AS ok").fetchone()
        if not row or row["ok"] != 1:
            raise StoreUnavailable("store did not answer the health query")
        conn.execute("SELECT COUNT(*) FROM users").fetchone()
        return {"store": str(config.data_dir()), "file": db_file()}
    except sqlite3.Error as exc:
        raise StoreUnavailable(f"store query failed: {exc}")
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


# ---- per-action idempotency keys (so a repeated money action books once) ----

def get_idempotent(conn: sqlite3.Connection, user_id: str, idem_key: str, path: str):
    if not idem_key:
        return None
    row = conn.execute(
        "SELECT response_json FROM idempotency WHERE user_id=? AND idem_key=? AND path=?",
        (user_id, idem_key, path),
    ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["response_json"])
    except ValueError:
        return None


def store_idempotent(conn: sqlite3.Connection, user_id: str, idem_key: str, path: str,
                     response: dict) -> None:
    if not idem_key:
        return
    conn.execute(
        "INSERT OR REPLACE INTO idempotency(user_id, idem_key, path, response_json, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, idem_key, path, json.dumps(response, default=str), config.now_iso()),
    )
