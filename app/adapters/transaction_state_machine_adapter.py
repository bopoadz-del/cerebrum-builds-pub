"""transaction_state_machine adapter for Handy's job states.

Configures the block's fail-closed machine with open, awarded, in_progress,
marked_done, paid, closed and the cancelled edges, with per-state actor guards;
transition outcomes are persisted in the jobs table and audited per entity.
"""

from __future__ import annotations

from .. import audit as audit_mod
from .. import lifecycle


def machine() -> dict:
    return lifecycle.machine()


def allowed(current: str, target: str, actor_role: str | None = None) -> dict:
    ok, reason = lifecycle.allowed_transition(current, target, actor_role)
    return {"allowed": ok, "reason": reason, "from": current, "to": target}


def transition(current: str, target: str, actor_role: str) -> dict:
    ok, reason = lifecycle.allowed_transition(current, target, actor_role)
    if not ok:
        raise lifecycle.LifecycleError(reason)
    return {"transitioned": True, "from": current, "to": target, "actor_role": actor_role}


def audit_transition(conn, actor: dict | None, job_id: str, from_status: str, to_status: str,
                     extra: dict | None = None) -> None:
    after = {"status": to_status}
    if extra:
        after.update(extra)
    audit_mod.append(conn, actor, "job.transitioned", "job", job_id,
                     before={"status": from_status}, after=after)
