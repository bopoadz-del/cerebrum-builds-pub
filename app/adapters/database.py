"""The database block: tables, rows, totals and health, tenant scoping beside the input."""

from __future__ import annotations

from typing import Any

from .. import db as dbmod


def database() -> Any:
    return dbmod.ensure_initialized()


def scoped(site_team_id: Any) -> Any:
    return dbmod.scoped(database(), site_team_id)


def health() -> dict[str, Any]:
    """Ask the database block itself whether the store answers."""
    try:
        db = dbmod.get_db()
        tables = db.list_tables()
        return {"healthy": True, "status": "healthy", "database": "connected", "tables": len(tables)}
    except Exception as exc:  # unreachable store or bad address
        return {"healthy": False, "status": "unhealthy", "database": f"unreachable: {type(exc).__name__}"}
