"""Logs every state change, answer, refusal, close, correction and withdrawal on the team's audit chain."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .. import clock
from .. import db as dbmod
from ..adapters import audit as audit_adapter


def plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def log_event(site_team_id: Any, principal_id: str, action: str, *, resource_type: str | None = None,
              resource_id: Any = None, category: str = "site", status: str = "ok",
              details: dict[str, Any] | None = None) -> None:
    audit_adapter.log(
        site_team_id, principal_id or "system", action,
        resource_type=resource_type, resource_id=resource_id, category=category, status=status,
        details=plain(details or {}),
    )


def log_state(db: Any, site_team_id: Any, record_type: str, record_id: Any, action: str,
              from_state: str | None, to_state: str | None, by_user: str,
              details: dict[str, Any] | None = None) -> None:
    now = clock.now_utc()
    try:
        scoped = dbmod.scoped(db, site_team_id)
        scoped.insert("state_history", {
            "record_type": record_type,
            "record_id": int(record_id),
            "action": action,
            "from_state": from_state,
            "to_state": to_state,
            "by_user": by_user,
            "at": now,
            "details": plain(details or {}),
        })
    except Exception:
        pass
    log_event(
        site_team_id, by_user, action,
        resource_type=record_type, resource_id=record_id,
        details={"from_state": from_state, "to_state": to_state, **(details or {})},
    )
