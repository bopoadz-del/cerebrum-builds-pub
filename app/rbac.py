"""Roles, party ownership and record-isolation filters.

Handy has three roles with distinct powers: customer, contractor and admin.
Every read path filters by the owning party taken from the signed-in user;
another party's record is invisible (404), never 403 and never the record.
The admin override is itself audited.
"""

from __future__ import annotations

import sqlite3

from . import audit as audit_mod
from .security import has_role, party_id


def is_admin(user: dict) -> bool:
    return has_role(user, "admin")


def audit_admin_override(conn: sqlite3.Connection, user: dict, entity_type: str,
                         entity_id: str, context: str = "read") -> None:
    if is_admin(user):
        audit_mod.append(
            conn, user, "admin.override.read", entity_type, entity_id,
            before=None, after={"override": True, "role": "admin", "context": context},
        )


def can_view_job(conn: sqlite3.Connection, user: dict, job) -> bool:
    if job is None:
        return False
    if is_admin(user):
        return True
    customer_profile = party_id(user, "customer")
    if customer_profile and job["customer_profile_id"] == customer_profile:
        return True
    contractor_profile = party_id(user, "contractor")
    if contractor_profile:
        if job["status"] == "open":
            return True
        if job["awarded_contractor_profile_id"] == contractor_profile:
            return True
    return False


def visible_jobs(conn: sqlite3.Connection, user: dict) -> list:
    rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC, job_id DESC").fetchall()
    if is_admin(user):
        return rows
    return [row for row in rows if can_view_job(conn, user, row)]


def can_view_invoice(conn: sqlite3.Connection, user: dict, invoice, job) -> bool:
    if invoice is None or job is None:
        return False
    if is_admin(user):
        return True
    customer_profile = party_id(user, "customer")
    if customer_profile and job["customer_profile_id"] == customer_profile:
        return True
    contractor_profile = party_id(user, "contractor")
    if contractor_profile and job["awarded_contractor_profile_id"] == contractor_profile:
        return True
    return False


def visible_invoices(conn: sqlite3.Connection, user: dict) -> list:
    rows = conn.execute(
        "SELECT i.invoice_id FROM invoices i ORDER BY i.issued_at DESC, i.invoice_id DESC"
    ).fetchall()
    out = []
    for item in rows:
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (item["invoice_id"],)).fetchone()
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (invoice["job_id"],)).fetchone()
        if can_view_invoice(conn, user, invoice, job):
            out.append(invoice)
    return out


def can_view_bid(conn: sqlite3.Connection, user: dict, bid, job) -> bool:
    if bid is None:
        return False
    if is_admin(user):
        return True
    contractor_profile = party_id(user, "contractor")
    if contractor_profile and bid["contractor_profile_id"] == contractor_profile:
        return True
    customer_profile = party_id(user, "customer")
    if customer_profile and job is not None and job["customer_profile_id"] == customer_profile:
        return True
    return False


def visible_bids(conn: sqlite3.Connection, user: dict) -> list:
    rows = conn.execute("SELECT * FROM bids ORDER BY created_at DESC, bid_id DESC").fetchall()
    if is_admin(user):
        return rows
    out = []
    for bid in rows:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (bid["job_id"],)).fetchone()
        if can_view_bid(conn, user, bid, job):
            out.append(bid)
    return out


def can_view_certificate(user: dict, certificate) -> bool:
    if certificate is None:
        return False
    if is_admin(user):
        return True
    contractor_profile = party_id(user, "contractor")
    return bool(contractor_profile and certificate["contractor_profile_id"] == contractor_profile)


def visible_certificates(conn: sqlite3.Connection, user: dict) -> list:
    rows = conn.execute(
        "SELECT * FROM certificates ORDER BY created_at DESC, certificate_id DESC"
    ).fetchall()
    if is_admin(user):
        return rows
    contractor_profile = party_id(user, "contractor")
    if not contractor_profile:
        return []
    return [row for row in rows if row["contractor_profile_id"] == contractor_profile]


def profile_user(conn: sqlite3.Connection, profile_id: str | None):
    if not profile_id:
        return None
    party = conn.execute("SELECT * FROM parties WHERE profile_id=?", (profile_id,)).fetchone()
    if not party:
        return None
    return conn.execute("SELECT * FROM users WHERE user_id=?", (party["user_id"],)).fetchone()


def profile_user_id(conn: sqlite3.Connection, profile_id: str | None) -> str | None:
    row = profile_user(conn, profile_id)
    return row["user_id"] if row else None


def profile_name(conn: sqlite3.Connection, profile_id: str | None) -> str | None:
    row = profile_user(conn, profile_id)
    return row["full_name"] if row else None


def contractor_profile_for_email(conn: sqlite3.Connection, email: str | None) -> str | None:
    if not email:
        return None
    row = conn.execute(
        "SELECT p.profile_id FROM parties p JOIN users u ON u.user_id = p.user_id "
        "WHERE p.role='contractor' AND u.email = ? COLLATE NOCASE",
        (email.strip().lower(),),
    ).fetchone()
    return row["profile_id"] if row else None


def user_email(conn: sqlite3.Connection, user_id: str | None) -> str | None:
    if not user_id:
        return None
    row = conn.execute("SELECT email FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row["email"] if row else None
