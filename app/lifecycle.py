"""Handy's strict job lifecycle rules.

States: open -> awarded -> in_progress -> marked_done -> paid -> closed, with
cancelled reachable from open, awarded and in_progress.  Illegal transitions are
refused rather than silently accepted, and a closed or cancelled record takes
no new work.
"""

from __future__ import annotations

STATES = ("open", "awarded", "in_progress", "marked_done", "paid", "closed", "cancelled")

# target state -> (allowed source states, allowed actor roles)
TRANSITIONS = {
    "awarded": (("open",), ("customer",)),
    "in_progress": (("awarded",), ("contractor", "admin")),
    "marked_done": (("in_progress",), ("customer",)),
    "paid": (("marked_done",), ("customer", "admin")),
    "closed": (("paid",), ("customer", "admin")),
    "cancelled": (("open", "awarded", "in_progress"), ("customer", "admin")),
}

TERMINAL_STATES = ("closed", "cancelled")


class LifecycleError(ValueError):
    """An illegal job transition was attempted."""


def allowed_transition(current: str, target: str, actor_role: str | None = None) -> tuple[bool, str]:
    if current not in STATES:
        return False, f"unknown job status {current!r}"
    if target not in TRANSITIONS:
        return False, f"unknown target status {target!r}"
    if current in TERMINAL_STATES:
        return False, f"job is {current}; a closed or cancelled record takes no new work"
    sources, actors = TRANSITIONS[target]
    if current not in sources:
        allowed = ", ".join(sources)
        return False, f"cannot move a job from {current} to {target} (only from {allowed})"
    if actor_role is not None and actor_role not in actors:
        return False, f"the {actor_role} role may not move a job to {target}"
    return True, "ok"


def assert_transition(current: str, target: str, actor_role: str | None = None) -> None:
    ok, reason = allowed_transition(current, target, actor_role)
    if not ok:
        raise LifecycleError(reason)


def machine() -> dict:
    return {
        "states": list(STATES),
        "transitions": {target: list(sources) for target, (sources, _) in TRANSITIONS.items()},
        "terminal": list(TERMINAL_STATES),
    }
