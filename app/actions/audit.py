"""Audit: every high-impact action lands in the tenant's audit trail.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  an audit row for another tenant, a silent success over a failed log
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "audit"
ENTITY = "audit"
BLOCK_IDS = ["audit"]


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    action = str(data.get("event") or "record_created").strip()
    logged = execute(
        "audit",
        {
            "action": action,
            "resource_type": data.get("resource_type") or "record",
            "resource_id": data.get("resource_id"),
            "principal_id": data.get("actor") or "operator",
            "status": "ok",
            "details": data.get("details") or "",
        },
        action="log",
    )
    if not ok(logged):
        return {"ok": False, "error": refusal(logged), "block": "audit"}
    record = {
        "actor": data.get("actor"),
        "event": action,
        "resource_type": data.get("resource_type"),
        "resource_id": data.get("resource_id"),
        "details": data.get("details"),
    }
    entry_ref = reference(action, data.get("resource_type"), data.get("resource_id"),
                          data.get("details"), prefix="audit")
    return {"ok": True, "record": record, "audit_entry": logged.get("entry"),
            "entry_ref": entry_ref}
