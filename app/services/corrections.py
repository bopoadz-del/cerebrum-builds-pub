"""Writes corrections with field, old value, new value, reason and who; the last corrected figure counts."""

from __future__ import annotations

from typing import Any

from .. import clock
from .. import db as dbmod
from . import audit_service


def text_value(value: Any) -> str:
    if value is None:
        return ""
    result = audit_service.plain(value)
    return "" if result is None else str(result)


def record_correction(db: Any, site_team_id: Any, record_type: str, record_id: Any, field: str,
                      old_value: Any, new_value: Any, reason: str, corrected_by: str) -> int:
    sc = dbmod.scoped(db, site_team_id)
    now = clock.now_utc()
    old_text = text_value(old_value)
    new_text = text_value(new_value)
    correction_id = sc.insert("corrections", {
        "record_type": record_type,
        "record_id": int(record_id),
        "field": field,
        "old_value": old_text,
        "new_value": new_text,
        "reason": reason,
        "corrected_by": corrected_by,
        "corrected_at": now,
    })
    audit_service.log_event(
        site_team_id, corrected_by, f"{record_type}.correct",
        resource_type=record_type, resource_id=record_id,
        details={"field": field, "old_value": old_text, "new_value": new_text, "reason": reason},
    )
    return int(correction_id)


def list_corrections(db: Any, site_team_id: Any, record_type: str, record_id: Any) -> list[dict[str, Any]]:
    sc = dbmod.scoped(db, site_team_id)
    rows = sc.read("corrections", {"record_type": record_type, "record_id": int(record_id)}, order="id")
    return [
        {
            "correction_id": r["id"],
            "field": r.get("field"),
            "old_value": r.get("old_value"),
            "new_value": r.get("new_value"),
            "reason": r.get("reason"),
            "corrected_by": r.get("corrected_by"),
            "corrected_at": clock.iso_site(r.get("corrected_at")),
        }
        for r in rows
    ]
