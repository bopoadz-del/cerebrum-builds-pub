"""governance_gate adapter: persisted approval records per contractor party and trade.

The contractor party raises the request when its certificate set for a trade is
complete; the approving admin's party approves it.  Self-approval by the same
user is refused and ``require_approved`` fails closed when no approved record
exists.  Unlike the block's in-process store, records are persisted in Handy's
database.
"""

from __future__ import annotations

import sqlite3

from .. import audit as audit_mod
from .. import config
from ..security import party_id


def get(conn: sqlite3.Connection, contractor_profile_id: str, trade: str):
    return conn.execute(
        "SELECT * FROM governance_approvals WHERE contractor_profile_id=? AND trade_category=?",
        (contractor_profile_id, trade),
    ).fetchone()


def _contractor_user_id(conn: sqlite3.Connection, contractor_profile_id: str) -> str | None:
    row = conn.execute(
        "SELECT user_id FROM parties WHERE profile_id=? AND role='contractor'",
        (contractor_profile_id,),
    ).fetchone()
    return row["user_id"] if row else None


def create_request(conn: sqlite3.Connection, contractor_profile_id: str, trade: str,
                   actor: dict | None = None):
    now = config.now_iso()
    existing = get(conn, contractor_profile_id, trade)
    if existing and existing["status"] == "approved":
        return existing
    conn.execute(
        "INSERT INTO governance_approvals(contractor_profile_id, trade_category, status, "
        "requested_by_profile_id, approved_by_user_id, approved_by_profile_id, reason, created_at, updated_at) "
        "VALUES (?, ?, 'pending', ?, NULL, NULL, NULL, ?, ?) "
        "ON CONFLICT(contractor_profile_id, trade_category) DO UPDATE SET "
        "status='pending', requested_by_profile_id=excluded.requested_by_profile_id, "
        "approved_by_user_id=NULL, approved_by_profile_id=NULL, updated_at=excluded.updated_at",
        (contractor_profile_id, trade, contractor_profile_id, now, now),
    )
    audit_mod.append(conn, actor, "governance.requested", "governance_approval",
                     f"{contractor_profile_id}:{trade}", before=None,
                     after={"contractor_profile_id": contractor_profile_id, "trade_category": trade,
                            "status": "pending"})
    return get(conn, contractor_profile_id, trade)


def approve(conn: sqlite3.Connection, admin_user: dict, contractor_profile_id: str, trade: str,
            reason: str) -> dict:
    approver_profile_id = party_id(admin_user, "admin")
    if approver_profile_id is not None and approver_profile_id == contractor_profile_id:
        create_request(conn, contractor_profile_id, trade, actor=admin_user)
        audit_mod.append(conn, admin_user, "governance.self_approval_refused", "governance_approval",
                         f"{contractor_profile_id}:{trade}", before=None,
                         after={"reason": "self-approval by the same party is refused"})
        return {"approved": False, "reason": "self-approval by the same party is refused"}
    now = config.now_iso()
    existing = get(conn, contractor_profile_id, trade)
    if not existing:
        create_request(conn, contractor_profile_id, trade, actor=admin_user)
    conn.execute(
        "UPDATE governance_approvals SET status='approved', approved_by_user_id=?, "
        "approved_by_profile_id=?, reason=?, updated_at=? "
        "WHERE contractor_profile_id=? AND trade_category=?",
        (admin_user["user_id"], approver_profile_id, reason, now,
         contractor_profile_id, trade),
    )
    row = get(conn, contractor_profile_id, trade)
    audit_mod.append(conn, admin_user, "governance.approved", "governance_approval",
                     f"{contractor_profile_id}:{trade}",
                     before={"status": existing["status"] if existing else None},
                     after={"status": "approved", "reason": reason,
                            "approved_by_user_id": admin_user["user_id"]})
    return {"approved": True, "record": dict(row)}


def withdraw(conn: sqlite3.Connection, admin_user: dict | None, contractor_profile_id: str,
             trade: str, reason: str) -> None:
    existing = get(conn, contractor_profile_id, trade)
    if not existing:
        return
    conn.execute(
        "UPDATE governance_approvals SET status='withdrawn', reason=?, updated_at=? "
        "WHERE contractor_profile_id=? AND trade_category=?",
        (reason, config.now_iso(), contractor_profile_id, trade),
    )
    audit_mod.append(conn, admin_user, "governance.withdrawn", "governance_approval",
                     f"{contractor_profile_id}:{trade}",
                     before={"status": existing["status"]},
                     after={"status": "withdrawn", "reason": reason})


def require_approved(conn: sqlite3.Connection, contractor_profile_id: str, trade: str) -> tuple[bool, str]:
    row = get(conn, contractor_profile_id, trade)
    if not row:
        return False, f"no governance approval record exists for trade {trade}"
    if row["status"] != "approved" or not row["approved_by_user_id"]:
        return False, f"governance approval for trade {trade} is {row['status']}"
    if row["approved_by_profile_id"] and row["approved_by_profile_id"] == contractor_profile_id:
        return False, f"governance approval for trade {trade} was self-approved"
    return True, "approved"
