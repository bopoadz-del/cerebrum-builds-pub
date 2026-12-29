"""Keeps the active site team per signed-in token: changed only by the switch route, cleared on sign-out."""

from __future__ import annotations

import hashlib
from typing import Any

from . import clock


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db: Any, user_id: str, token: str, session_id: str, site_team_id: Any) -> None:
    existing = db.read("sessions", {"token_hash": token_hash(token)}, limit=1)
    if existing:
        db.update("sessions", {"site_team_id": site_team_id, "session_id": session_id}, {"token_hash": token_hash(token)})
        return
    db.insert("sessions", {
        "user_id": user_id,
        "token_hash": token_hash(token),
        "session_id": session_id or "",
        "site_team_id": site_team_id,
        "created_at": clock.now_utc(),
    })


def find_session(db: Any, token: str) -> dict[str, Any] | None:
    rows = db.read("sessions", {"token_hash": token_hash(token)}, limit=1)
    return rows[0] if rows else None


def set_team(db: Any, token: str, site_team_id: Any) -> None:
    db.update("sessions", {"site_team_id": site_team_id}, {"token_hash": token_hash(token)})


def clear_token(db: Any, token: str) -> None:
    try:
        db.delete("sessions", {"token_hash": token_hash(token)})
    except Exception:
        pass


def clear_user_sessions(db: Any, user_id: str, keep_token: str | None = None) -> None:
    try:
        where = {"user_id": user_id}
        if keep_token:
            db.delete("sessions", {"user_id": user_id, "token_hash": {"!=": token_hash(keep_token)}})
        else:
            db.delete("sessions", where)
    except Exception:
        pass
