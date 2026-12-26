"""Replay-safe transitions, idempotency keys and per-record trails.

The actor-guarded transition, replay safety and trail patterns are taken from the
transaction_state_machine block; the concrete-pour status tables are the product's own.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable, Optional

from .errors import conflict, unprocessable
from .store import store, wrap_try_again

# ---------- idempotency ----------

def idempotent_get(t: Any, customer_id: str, scope: str, key: Optional[str]) -> Optional[dict[str, Any]]:
    if not key:
        return None
    rows = t.read("idempotency_keys", {"customer_id": customer_id, "scope": scope, "key": key}, limit=1)
    if not rows:
        return None
    try:
        return json.loads(rows[0]["response_json"])
    except Exception:
        return None


def idempotent_put(t: Any, customer_id: str, scope: str, key: Optional[str], response: dict[str, Any]) -> None:
    if not key:
        return
    import uuid
    now = _now_iso()
    try:
        t.insert("idempotency_keys", {
            "id": "idem_" + uuid.uuid4().hex,
            "customer_id": customer_id,
            "scope": scope,
            "key": str(key)[:255],
            "response_json": json.dumps(response, default=str),
            "created_at": now,
        })
    except Exception:
        # A concurrent caller with the same key won; its response is the stored one.
        pass


def _now_iso() -> str:
    from .clock import now_utc
    return now_utc().isoformat()


def run_write(customer_id: str, scope: str, key: Optional[str], fn: Callable[[Any], dict[str, Any]]) -> dict[str, Any]:
    """Run one check-and-write inside one database transaction, with idempotency and retry."""
    last_error: Optional[Exception] = None
    for _ in range(8):
        try:
            with store().transaction() as t:
                existing = idempotent_get(t, customer_id, scope, key)
                if existing is not None:
                    return existing
                response = fn(t)
                idempotent_put(t, customer_id, scope, key, response)
                return response
        except Exception as exc:  # TryAgain only; other exceptions propagate
            from .store import is_try_again
            if is_try_again(exc):
                last_error = exc
                import time
                time.sleep(0.02)
                continue
            raise
    raise conflict(f"another change is in the way; nothing was saved: {last_error}")


# ---------- transitions ----------

class TransitionTable:
    def __init__(self, order: Iterable[str], allowed_actors: dict[str, set[str]], *, step_name: Optional[str] = None) -> None:
        self.order = list(order)
        self.allowed_actors = allowed_actors
        self.step_name = step_name

    def next_of(self, current: str) -> Optional[str]:
        if current not in self.order:
            return None
        idx = self.order.index(current)
        return self.order[idx + 1] if idx + 1 < len(self.order) else None

    def check(self, current: str, target: str, actor_role: Optional[str]) -> None:
        if target not in self.order:
            raise unprocessable(f"{self.step_name or 'status'} must be one of: {', '.join(self.order)}", self.step_name or "status")
        if current == target:
            return  # replay: already there
        nxt = self.next_of(current)
        if target != nxt:
            raise conflict(f"cannot move from {current} to {target}: the next step is {nxt or 'none'}")
        allowed = self.allowed_actors.get(target, set())
        if allowed and actor_role not in allowed:
            from .errors import forbidden
            raise forbidden(f"role {actor_role!r} may not move a non-conformance to {target}; allowed: {', '.join(sorted(allowed))}")


NCR_STATUSES = ["RAISED", "ACKNOWLEDGED", "DISPOSITION PROPOSED", "DISPOSITION REVIEWED",
                "APPROVED", "IMPLEMENTING", "VERIFYING", "CLOSED"]
NCR_TRANSITIONS = TransitionTable(
    NCR_STATUSES,
    {
        "ACKNOWLEDGED": {"contractor", "supervising_engineer", "quality_manager", "client_representative", "admin"},
        "DISPOSITION PROPOSED": {"contractor", "admin"},
        "DISPOSITION REVIEWED": {"quality_manager", "admin"},
        "APPROVED": {"client_representative", "admin"},
        "IMPLEMENTING": {"contractor", "admin"},
        "VERIFYING": {"contractor", "admin"},
        "CLOSED": {"supervising_engineer", "admin"},
    },
    step_name="target_status",
)

POUR_ORDER = ["planned", "held", "in_progress", "finished", "closed"]
INSPECTION_RESULTS = ["ACCEPTED", "CONDITIONAL", "REJECTED"]
