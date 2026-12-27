"""Product-owned pour lifecycle: actor-guarded, idempotent, fail-closed transitions adapted from transaction_state_machine."""

from __future__ import annotations

from app.config import policy
from app.core.errors import conflict

STAGES = policy.POUR_STAGES
PLACED_STAGES = policy.PLACED_STAGES
PRE_PLACEMENT_STAGES = policy.PRE_PLACEMENT_STAGES

_ALLOWED: dict[str, tuple[str, ...]] = {
    "planned": ("inspection_requested", "called_off"),
    "inspection_requested": ("inspection_passed", "called_off"),
    "inspection_passed": ("placed", "called_off"),
    "placed": ("curing",),
    "curing": ("formwork_removed",),
    "formwork_removed": ("closed",),
    "closed": (),
    "called_off": (),
}

#: The permission that guards the move into each stage (checked by the services from the session).
MOVE_PERMISSION: dict[str, str] = {
    "inspection_requested": "inspection.raise",
    "inspection_passed": "inspection.decide",
    "placed": "pour.move",
    "curing": "pour.move",
    "formwork_removed": "removal.complete",
    "closed": "pour.close",
    "called_off": "pour.call_off",
}


def allowed_next(stage: str) -> tuple[str, ...]:
    return _ALLOWED.get(stage, ())


def advance(current: str, target: str) -> str:
    """Move forward one step only; repeated presses and skipped or backward moves are refused with the stage that stands."""
    if current == target:
        raise conflict(f"The pour is already {current}; a repeated move changes nothing")
    if target not in _ALLOWED.get(current, ()):
        allowed = _ALLOWED.get(current, ())
        if not allowed:
            raise conflict(f"The pour is {current} and takes no further stage move")
        raise conflict(
            f"The pour is {current} and cannot move to {target}; it can move to {', '.join(allowed)}"
        )
    return target


def require_stage(pour: dict, allowed: tuple[str, ...], action: str) -> None:
    stage = pour.get("stage")
    if stage not in allowed:
        raise conflict(
            f"Cannot {action}: the pour is {stage}; this needs the pour to be {', '.join(allowed)}"
        )


def concrete_is_placed(pour: dict) -> bool:
    """Concrete counts as placed from the recorded placement point on: placed, curing and formwork_removed."""
    return pour.get("stage") in PLACED_STAGES


def is_locked(pour: dict) -> bool:
    return pour.get("stage") in policy.LOCKED_POUR_STAGES
