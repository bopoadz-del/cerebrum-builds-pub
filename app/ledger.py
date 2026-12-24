"""Ledger reads: contractor payouts and the platform ledger.

Every ledger line is separate: holds, releases, refunds, invoice adjustments,
platform fee, VAT and contractor net each appear as their own AED line with the
actor and time.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from . import db, rbac, security
from .models import ledger_reply

router = APIRouter()

CONTRACTOR_ENTRY_TYPES = (
    "release_contractor_net",
    "adjustment_contractor_net",
    "refund_contractor_net",
)


@router.get("/v1/payouts")
def list_payouts(request: Request):
    user = security.current_user(request)
    is_admin = rbac.is_admin(user)
    contractor_profile = security.party_id(user, "contractor")
    if not is_admin and not contractor_profile:
        from .models import forbidden
        raise forbidden("payouts are visible to the contractor who earned them and to platform admins")
    with db.transaction() as conn:
        if is_admin:
            rbac.audit_admin_override(conn, user, "ledger", "payouts", "list_payouts")
            rows = conn.execute(
                "SELECT * FROM ledger WHERE entry_type IN (?, ?, ?) "
                "ORDER BY created_at ASC, entry_id ASC",
                CONTRACTOR_ENTRY_TYPES,
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM ledger WHERE contractor_profile_id=? AND entry_type IN (?, ?, ?) "
                "ORDER BY created_at ASC, entry_id ASC",
                (contractor_profile, *CONTRACTOR_ENTRY_TYPES),
            ).fetchall()
    return [ledger_reply(row) for row in rows]


@router.get("/v1/ledger")
def read_ledger(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM ledger ORDER BY created_at ASC, entry_id ASC"
        ).fetchall()
    return [ledger_reply(row) for row in rows]
