"""Work-order state transitions, actor guards and idempotent replay."""
from __future__ import annotations

from app.errors import ApiError

TRANSITIONS: dict[str, dict[str, str]] = {
    "start": {"assigned": "in_progress"},
    "hold": {"assigned": "on_hold", "in_progress": "on_hold"},
    "resume": {"on_hold": "in_progress"},
    "verify": {"completed": "verified"},
    "close": {"completed": "closed", "verified": "closed"},
    "cancel": {
        "open": "cancelled", "assigned": "cancelled", "in_progress": "cancelled",
        "on_hold": "cancelled", "completed": "cancelled", "verified": "cancelled", "disputed": "cancelled",
    },
    "refuse": {"assigned": "cancelled", "in_progress": "cancelled", "on_hold": "cancelled"},
    "dispute": {
        "assigned": "disputed", "in_progress": "disputed", "on_hold": "disputed",
        "completed": "disputed", "verified": "disputed",
    },
    "resolve_done": {"disputed": "closed"},
    "resolve_cancel": {"disputed": "cancelled"},
    "no_answer": {"assigned": "cancelled", "in_progress": "cancelled", "on_hold": "cancelled"},
}

EVENTS = list(TRANSITIONS.keys())

ASSIGNEE_EVENTS = {"start", "hold", "resume", "refuse", "dispute"}
OFFICE_ONLY_EVENTS = {"verify", "close", "cancel", "resolve_done", "resolve_cancel", "no_answer"}


def next_status(current: str, event: str) -> str:
    if event not in TRANSITIONS:
        raise ApiError(422, f"event must be one of: {', '.join(EVENTS)}", field="event")
    target = TRANSITIONS[event].get(current)
    if target is None:
        raise ApiError(409, f"event {event!r} cannot move a work order whose status is {current!r}")
    return target


def is_assignee(user: dict, work_order: dict) -> bool:
    if user.get("role") == "technician" and work_order.get("assigned_user_id") == user.get("id"):
        return True
    if user.get("role") == "contractor" and work_order.get("assigned_contractor_id") and work_order.get("assigned_contractor_id") == user.get("contractor_id"):
        return True
    return False


def actor_allowed(user: dict, work_order: dict, event: str) -> bool:
    if user.get("role") == "office_manager":
        return True
    if event in OFFICE_ONLY_EVENTS:
        return False
    if event in ASSIGNEE_EVENTS:
        return is_assignee(user, work_order)
    return False


def require_actor(user: dict, work_order: dict, event: str) -> None:
    if not actor_allowed(user, work_order, event):
        raise ApiError(403, "only the assignee (for their own steps) or an office manager may move this work order")
