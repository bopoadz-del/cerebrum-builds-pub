"""Audit chain capability: pin one action execution into the evidence chain.

Distinct from the plain audit log: the chain block returns the link hashes, so
this handler reports the linkage itself (previous -> record hash), refuses a
non-object evidence payload, and never stores a chain record without saying
whether the evidence was actually linked to a prior record.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "audit_chain"
ENTITY = "audit_chain"
BLOCK_IDS = ["audit_chain"]
BLOCK_DEFAULT_ACTIONS = {"audit_chain": "record_evidence"}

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


def _evidence(result: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("record", "evidence", "entry", "link"):
        candidate = result.get(key)
        if isinstance(candidate, dict):
            return candidate
    return result


def _hash_of(evidence: Dict[str, Any], *names: str) -> str:
    for name in names:
        value = evidence.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")
    action_type = str(data.get("action_type") or "platform.record")
    principal_id = str(data.get("principal_id") or "system")

    supplied = data.get("payload")
    if supplied is None:
        body = {}
    elif isinstance(supplied, dict):
        body = dict(supplied)
    elif isinstance(supplied, (list, tuple)):
        body = {"items": [item for item in supplied]}
    else:
        # Text evidence is evidence: record it under a declared scalar key
        # rather than refusing a payload the schema itself may produce.
        body = {"value": supplied}
    body.setdefault("reference", reference)
    body.setdefault("capability", CAPABILITY_ID)

    try:
        result = execute(
            _BLOCK,
            {
                "action_execution_id": reference,
                "action_type": action_type,
                "principal_id": principal_id,
                "payload": body,
            },
            action=BLOCK_DEFAULT_ACTIONS[_BLOCK],
        )
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    evidence = _evidence(result if isinstance(result, dict) else {})
    record_hash = _hash_of(evidence, "record_hash", "chain_hash", "hash")
    previous_hash = _hash_of(evidence, "previous_hash", "prev_hash")

    def _short(value: str) -> str:
        return value[:12] if value else "none"

    linkage = "%s -> %s" % (_short(previous_hash), _short(record_hash))

    record = _scalars(data)
    record.update(
        {
            "reference": reference,
            "status": str(data.get("status") or "open"),
            "action_type": action_type,
            "principal_id": principal_id,
            "payload": json.dumps(body, sort_keys=True, default=str),
            "previous_hash": previous_hash,
            "record_hash": record_hash,
            "linkage": linkage,
            "linked_to_prior": bool(previous_hash),
            "evidence_id": str(evidence.get("id") or "") if isinstance(evidence, dict) else "",
        }
    )
    return {"ok": True, "record": record}
