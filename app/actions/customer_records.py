"""Customer records: capture an enquiry once, recognise repeat customers.

SCOPE
  READS  the request payload, the tenant repository the route injects
  WRITES the response only (the route performs tenant-scoped persistence)
  NEVER  a client-supplied tenant, a second customer row for the same person
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "customer_records"
ENTITY = "customer_records"
BLOCK_IDS = ["database"]


def _identity(data: Dict[str, Any]) -> Dict[str, str]:
    return {
        "email": str(data.get("email") or "").strip().lower(),
        "phone": str(data.get("phone") or "").strip(),
        "service_address": str(data.get("service_address") or "").strip(),
    }


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    probe = execute("database", {"sql": "SELECT 1 AS one"}, action="query")
    if not ok(probe):
        return {"ok": False, "error": refusal(probe), "block": "database"}
    email = str(data.get("email") or "").strip().lower()
    record = {
        "full_name": data.get("full_name"),
        "phone": data.get("phone"),
        "email": email or None,
        "service_address": data.get("service_address"),
        "notes": data.get("notes"),
    }
    identity = _identity(data)
    existing = None
    if repo is not None and any(identity.values()):
        existing = repo.find_customer(identity)
    identity_ref = reference(identity.get("phone"), identity.get("email"), prefix="cust")
    if existing:
        return {"ok": True, "record": existing, "matched_id": existing.get("id"),
                "repeat_customer": True, "customer_ref": identity_ref,
                "database_probe": probe.get("count")}
    return {"ok": True, "record": record, "repeat_customer": False,
            "customer_ref": identity_ref, "database_probe": probe.get("count")}
