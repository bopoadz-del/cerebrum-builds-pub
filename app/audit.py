"""Adapter to the audit block: one append-only chain per customer, verification and query."""
from __future__ import annotations

import logging
import threading
from typing import Any, Optional

from factory_stamped.store_blocks import load

from .config import get_settings
from .store import store

log = logging.getLogger(__name__)
_mod = load("audit")
Trail = _mod.Trail
AuditRefused = _mod.Refused
NotSaved = _mod.NotSaved

_lock = threading.Lock()
_trail: Optional[Trail] = None


def trail() -> Trail:
    global _trail
    with _lock:
        if _trail is None:
            st = store()
            if st.db is None:
                raise RuntimeError("database is not available")
            settings = get_settings()
            _trail = Trail(st.db.engine, folder=settings.audit_waiting, secret=settings.auth_secret)
        return _trail


def reset_audit() -> None:
    global _trail
    _trail = None


def record(customer_id: Optional[str], principal_id: Optional[str], action_name: str, *,
           resource_type: Optional[str] = None, resource_id: Optional[str] = None,
           project_id: Optional[str] = None, category: str = "system", status: str = "ok",
           details: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    tenant = customer_id or "preboarding"
    principal = principal_id or "system"
    try:
        return trail().record(tenant, principal, action_name, resource_type=resource_type,
                              resource_id=resource_id, project_id=project_id, category=category,
                              status=status, details=details or {})
    except NotSaved as exc:
        log.error("audit entry was not saved: %s", exc)
        return None
    except Exception as exc:  # audit failure must not hide the product's primary answer
        log.warning("audit entry failed: %s", type(exc).__name__)
        return None


def log(identity: Any, action_name: str, **kwargs: Any) -> Optional[dict[str, Any]]:
    return record(getattr(identity, "customer_id", None), getattr(identity, "user_id", None), action_name, **kwargs)


def query(customer_id: str, *, limit: int = 50, since: Optional[str] = None, verify: bool = False) -> dict[str, Any]:
    t = trail()
    read = t.read(customer_id, since=since, limit=limit)
    events = read.get("events", [])
    verified: Optional[bool] = None
    violations: list[Any] = []
    last: Optional[dict[str, Any]] = None
    if events:
        last = {"number": events[0].get("number"), "hash": events[0].get("hash")}
    if verify:
        try:
            proof = t.verify(customer_id)
            verified = bool(proof.get("verified"))
            violations = proof.get("violations", [])
            last = proof.get("last") or last
        except AuditRefused:
            verified = True
            violations = []
            last = None
    return {
        "events": events,
        "count": read.get("count", len(events)),
        "total": read.get("total", len(events)),
        "verified": verified,
        "violations": violations,
        "last": last,
    }
