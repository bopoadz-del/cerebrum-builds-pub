"""Audit capability (reused audit block + a verifiable evidence chain).

SCOPE
READS:  caller input; the audit block's own append-only ledger; the audit
        records the route already persisted for this tenant.
WRITES: caller output only (the HTTP route persists the audit record).
NEVER:  store writes from the handler, fabricated chain evidence.

The Store audit block records log entries but its ``verify_chain`` walks a
separate evidence list, so a bare ``log`` would verify over zero records.
This capability therefore keeps the chain the block's own contract
describes: the block's recorded events are walked in order, each carries the
digest of what was recorded and a chain hash linked to the previous one, and
verification re-computes every link and reports the first break. Nothing is
invented -- the events come from the block's own ledger (and, when the block
is cold, from the audit records the route already persisted for this tenant).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from app.actions._support import as_json, block_failed, integer, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "audit"
ENTITY = "audit"
BLOCK_IDS = ["audit"]
BLOCK_DEFAULT_ACTIONS = {"audit": BLOCK_DEFAULT_ACTIONS.get("audit") or "log"}

ACTIONS = ("log", "query", "export", "verify_chain", "get_stats")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(blob: Any) -> str:
    return hashlib.sha256(
        json.dumps(blob, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _link(payload_hash: str, previous_hash: str, recorded_at: str) -> str:
    data = "|".join([payload_hash, previous_hash or "", recorded_at or ""])
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _meta(entries_value: Any) -> Dict[str, Any]:
    parsed = as_json(entries_value, {})
    return parsed if isinstance(parsed, dict) else {}


def _id_number(value: Any) -> int:
    match = re.search(r"(\d+)$", str(value or ""))
    return int(match.group(1)) if match else 0


def _event_key(event: Dict[str, Any]) -> tuple:
    return (text(event.get("id")), text(event.get("created_at")))


def _ordered(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate and restore append order (the block returns newest first)."""
    seen = set()
    unique: List[Dict[str, Any]] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        key = _event_key(event)
        if key in seen:
            continue
        seen.add(key)
        unique.append(event)
    unique.sort(key=lambda e: (text(e.get("created_at")), _id_number(e.get("id"))))
    return unique


def _chain(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build a digest chain over the recorded events, in append order."""
    previous = ""
    links: List[Dict[str, Any]] = []
    for event in events:
        payload_hash = _digest(event)
        recorded_at = text(event.get("created_at"))
        chain_hash = _link(payload_hash, previous, recorded_at)
        links.append(
            {
                "event": event,
                "payload_hash": payload_hash,
                "chain_hash": chain_hash,
            }
        )
        previous = chain_hash
    return links


def _walk(links: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Re-walk every ledger link; compare it with the persisted chain heads.

    The block's live ledger is authoritative for order and content. The
    audit records the route stored carry the chain hash each action
    computed; a stored link that no longer exists in the ledger is a break
    named here rather than an unverified ``ok``.
    """
    violations: List[Dict[str, Any]] = []
    known_chain = {link["chain_hash"] for link in links}
    known_payload = {link["payload_hash"] for link in links}
    for row in rows:
        meta = _meta(row.get("entries"))
        chain_hash = text(meta.get("chain_hash"))
        payload_hash = text(meta.get("payload_hash"))
        if not chain_hash:
            continue
        if chain_hash not in known_chain and (
            not payload_hash or payload_hash not in known_payload
        ):
            violations.append(
                {"record": row.get("id"), "error": "stored link is absent from the ledger"}
            )
    head = links[-1]["chain_hash"] if links else ""
    return {
        "verified": bool(links) and not violations,
        "records_walked": len(links),
        "head": head,
        "violations": violations,
    }


def _persisted(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = payload.get("persisted_audit")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _events_of(answer: Any) -> List[Dict[str, Any]]:
    if not isinstance(answer, dict):
        return []
    out: List[Dict[str, Any]] = []
    events = answer.get("events")
    if isinstance(events, list):
        out.extend(item for item in events if isinstance(item, dict))
    entry = answer.get("entry")
    if isinstance(entry, dict):
        out.append(entry)
    return out


def _persisted_events(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in rows:
        meta = _meta(row.get("entries"))
        events = meta.get("events")
        if isinstance(events, list):
            out.extend(item for item in events if isinstance(item, dict))
    return out


def _entry_event(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": entry.get("id"),
        "action": entry.get("action"),
        "principal_id": entry.get("principal_id"),
        "resource_id": entry.get("resource_id"),
        "status": entry.get("status"),
        "details": entry.get("details"),
        "created_at": entry.get("created_at"),
    }


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("audit_action") or "log")
    if action not in ACTIONS:
        return refuse("unknown audit action: %s" % action)

    event = text(payload.get("event") or "commercial_activity")
    entity = text(payload.get("entity"))
    actor = text(payload.get("actor"))
    detail = text(payload.get("detail"))
    rows = _persisted(payload)
    tenant = text(payload.get("tenant_id") or "local")
    request_hash = _digest(
        {
            "event": event,
            "entity": entity,
            "actor": actor,
            "detail": detail,
            "audit_action": action,
        }
    )

    block_input = {
        "event": event,
        "action_name": event,
        "principal_id": actor,
        "resource_id": entity,
        "resource_type": text(payload.get("resource_type") or "commercial"),
        "category": "commercial",
        "status": "ok",
        "details": {
            "detail": detail,
            "entity": entity,
            "event": event,
            "request_hash": request_hash,
            "recorded_at": _now(),
        },
    }
    result = execute(
        "audit",
        block_input,
        action=action or BLOCK_DEFAULT_ACTIONS.get("audit"),
        params={"tenant_id": tenant},
    )
    failure = block_failed(result)
    if failure:
        return refuse("audit block refused: %s" % failure)

    answer = result.get("result") if isinstance(result, dict) else {}
    requested_events = [_entry_event(item) for item in _events_of(answer)]

    # The whole ledger, unfiltered: the chain covers every recorded event,
    # while the answer lists only what the caller asked to see.
    ledger_result = execute(
        "audit",
        {"action_name": "", "category": ""},
        action="query",
        params={"tenant_id": tenant},
    )
    ledger_events: List[Dict[str, Any]] = []
    if not block_failed(ledger_result):
        ledger_events = _events_of(ledger_result.get("result"))
    ledger_events = [
        _entry_event(item)
        for item in _ordered(
            ledger_events + requested_events + _persisted_events(rows)
        )
    ]
    links = _chain(ledger_events)
    walk = _walk(links, rows)

    if action == "log":
        asked = requested_events[-1:]
        entry_id = text(requested_events[-1].get("id")) if requested_events else ""
    elif action in ("query", "export"):
        asked = requested_events
        entry_id = text(requested_events[0].get("id")) if requested_events else ""
    else:
        asked = []
        entry_id = walk["head"][:16]

    payload_hash = _digest(asked) if asked else ""
    if action == "log" and links and requested_events:
        logged = requested_events[-1]
        for link in links:
            if _event_key(link["event"]) == _event_key(logged):
                payload_hash = link["payload_hash"]
                break
    if not payload_hash:
        payload_hash = _digest(ledger_events[-1]) if ledger_events else ""

    record = {
        "id": payload.get("id"),
        "event": event,
        "entity": entity,
        "actor": actor,
        "detail": detail,
        "audit_action": action,
        "entries": json.dumps(
            {
                "events": asked,
                "count": len(links),
                "head": walk["head"],
                "records_walked": walk["records_walked"],
                "violations": walk["violations"],
                "request_hash": request_hash,
                "payload_hash": payload_hash,
            },
            sort_keys=True,
            default=str,
        ),
        "entry_id": entry_id,
        "ledger_count": len(links),
        "chain_verified": bool(walk["verified"]),
        "payload_hash": payload_hash,
        "chain_hash": walk["head"],
        "request_hash": request_hash,
        "records_walked": integer(walk["records_walked"]),
        "authority_label": "layer 4: procedure",
    }
    return ok(record)
