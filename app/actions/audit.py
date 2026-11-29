"""Audit capability: append one provenance-stamped audit trail entry.

The locked audit block owns the append-only ledger; this handler owns the
*shape* of the entry it asks for: actor, action name, entity, entity id and a
details object that always names the capability and record that produced it.
The formatted provenance string is built here, so a reader of the stored
record never has to re-join the trail to know who did what to which record.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "audit"
ENTITY = "audit"
BLOCK_IDS = ["audit"]
BLOCK_DEFAULT_ACTIONS = {"audit": "log"}

_BLOCK = BLOCK_IDS[0]


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _scalars(data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        key: value
        for key, value in data.items()
        if isinstance(value, (str, int, float, bool)) and value not in (None, "")
    }


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")
    actor = str(data.get("actor") or "system")
    action_name = str(data.get("action") or "platform.audit")
    entity = str(data.get("entity") or "platform")
    entity_id = str(data.get("entity_id") or reference)

    raw_details = data.get("details")
    details = dict(raw_details) if isinstance(raw_details, dict) else {}
    details.setdefault("capability", CAPABILITY_ID)
    details.setdefault("reference", reference)
    if data.get("note") not in (None, ""):
        details.setdefault("note", str(data.get("note")))

    try:
        result = execute(
            _BLOCK,
            {
                "actor": actor,
                "action_name": action_name,
                "entity": entity,
                "entity_id": entity_id,
                "details": details,
            },
            action=BLOCK_DEFAULT_ACTIONS[_BLOCK],
        )
    except Exception as exc:  # noqa: BLE001 -- a block failure is data, never a 500
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    entry = result.get("entry")
    entry = entry if isinstance(entry, dict) else {}
    entry_id = str(entry.get("id") or "")
    created_at = str(entry.get("created_at") or "")

    # Provenance line: who, what, which record, and the ledger id that proves it.
    provenance = "%s %s on %s/%s recorded as %s at %s" % (
        actor,
        action_name,
        entity,
        entity_id,
        entry_id or "unidentified-entry",
        created_at or "unknown-time",
    )

    record = _scalars(data)
    record.update(
        {
            "reference": reference,
            "status": str(data.get("status") or "open"),
            "actor": actor,
            "action": action_name,
            "entity": entity,
            "entity_id": entity_id,
            "details": json.dumps(details, sort_keys=True, default=str),
            "entry_id": entry_id,
            "entry_status": str(entry.get("status") or "ok"),
            "recorded_at": created_at,
            "provenance": provenance,
        }
    )
    return {"ok": True, "record": record}
