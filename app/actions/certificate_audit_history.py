"""Attributable, replayable audit history for certificate changes."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "certificate_audit_history"
BLOCK_IDS = ["audit"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    certificate = domain.text(data.get("certificate_reference"))
    actor = domain.text(data.get("actor"), "operator")
    event = domain.text(data.get("event"), "certificate.updated")
    changes = domain.json_text(data.get("changes", {}))

    entry = execute(
        "audit",
        {
            "event": event,
            "principal_id": actor,
            "resource_type": "payment_certificate",
            "resource_id": certificate,
            "details": {"changes": changes},
        },
        action="log",
        tenant_id="local",
    )
    if block_refused(entry):
        return {"ok": False, "error": "audit block refused: %s" % entry.get("error")}

    recorded = (entry.get("entry") or {}) if isinstance(entry, dict) else {}
    result = {
        "certificate_reference": certificate,
        "actor": actor,
        "event": event,
        "changes": changes,
        "recorded_at": recorded.get("created_at") or domain.now_iso(),
        "audit_entry_id": recorded.get("id"),
        "replayable": True,
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
