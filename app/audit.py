"""Append-only hash-chained audit trail.

Each entry carries the previous entry's hash and its own, so tampering is
detectable by walking the chain; there is no update or delete path here.  Every
create, change, approval, award, payment, release and export records who did
it, when, which record changed and the value before and after.
"""

from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Request

from . import config, db, security
from .adapters import evidence_verifier_adapter as evidence
from .models import audit_reply, parse_date_query, request_parameters

router = APIRouter()

GENESIS = "0" * 64


def _canon(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, sort_keys=True, default=str)


def append(conn: sqlite3.Connection, actor: dict | None, action: str, entity_type: str | None,
           entity_id: str | None, before=None, after=None) -> dict:
    actor_user_id = actor.get("user_id") if actor else None
    actor_email = actor.get("email") if actor else None
    created_at = config.now_iso()
    before_json = _canon(before)
    after_json = _canon(after)
    last = conn.execute(
        "SELECT audit_id, entry_hash FROM audit ORDER BY audit_id DESC LIMIT 1"
    ).fetchone()
    seq = (last["audit_id"] + 1) if last else 1
    prev_hash = last["entry_hash"] if last else GENESIS
    entry_hash = evidence.chain_hash(
        prev_hash, seq, actor_user_id, action, entity_type, entity_id,
        before_json, after_json, created_at,
    )
    conn.execute(
        "INSERT INTO audit(audit_id, actor_user_id, actor_email, action, entity_type, entity_id, "
        "before_json, after_json, created_at, prev_hash, entry_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (seq, actor_user_id, actor_email, action, entity_type, entity_id,
         before_json, after_json, created_at, prev_hash, entry_hash),
    )
    return conn.execute("SELECT * FROM audit WHERE audit_id=?", (seq,)).fetchone()


def query(conn: sqlite3.Connection, action: str | None = None,
          date_from=None, date_to=None) -> list:
    rows = conn.execute("SELECT * FROM audit ORDER BY audit_id ASC").fetchall()
    out = []
    for row in rows:
        if action:
            if not (row["action"] == action or row["action"].startswith(action + ".")):
                continue
        if date_from or date_to:
            day = config.local_date_of(row["created_at"])
            if date_from and day < date_from:
                continue
            if date_to and day > date_to:
                continue
        out.append(row)
    return out


def verify_chain(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT * FROM audit ORDER BY audit_id ASC").fetchall()
    prev = GENESIS
    for index, row in enumerate(rows, start=1):
        entry = dict(row)
        if row["audit_id"] != index:
            return {
                "valid": False,
                "count": len(rows),
                "first_broken_seq": row["audit_id"],
                "message": f"audit sequence gap at entry {row['audit_id']} (expected {index})",
            }
        if row["prev_hash"] != prev:
            return {
                "valid": False,
                "count": len(rows),
                "first_broken_seq": row["audit_id"],
                "message": f"audit entry {row['audit_id']} does not link to its predecessor",
            }
        if not evidence.verify_entry(entry):
            return {
                "valid": False,
                "count": len(rows),
                "first_broken_seq": row["audit_id"],
                "message": f"audit entry {row['audit_id']} content does not match its chain hash",
            }
        prev = row["entry_hash"]
    return {"valid": True, "count": len(rows), "first_broken_seq": None,
            "message": "audit chain intact"}


@router.get("/v1/audit")
async def read_audit(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    params = await request_parameters(request)
    action = params.get("action") or None
    date_from = parse_date_query(params.get("date_from"), "date_from")
    date_to = parse_date_query(params.get("date_to"), "date_to")
    if date_from and date_to and date_from > date_to:
        from .models import unprocessable
        raise unprocessable("date_from", "must not be after date_to")
    with db.transaction() as conn:
        from .adapters import audit_adapter
        rows = audit_adapter.query(conn, action=action, date_from=date_from, date_to=date_to)
    return [audit_reply(row) for row in rows]


@router.get("/v1/audit/verify")
def verify_audit(request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    with db.transaction() as conn:
        from .adapters import audit_adapter
        result = audit_adapter.verify_chain(conn)
    return result

