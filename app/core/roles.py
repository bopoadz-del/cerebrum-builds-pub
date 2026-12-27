"""The complete role matrix and the correction rules stated by the product."""

from __future__ import annotations

from app.config import policy

READ = "record.read"
POUR_CREATE = "pour.create"
POUR_MOVE = "pour.move"
POUR_CALL_OFF = "pour.call_off"
POUR_CLOSE = "pour.close"
POUR_DELETE = "pour.delete"
INSPECTION_RAISE = "inspection.raise"
INSPECTION_DECIDE = "inspection.decide"
INSPECTION_TAKE_BACK = "inspection.take_back"
READING_RECORD = "reading.record"
REMOVAL_RAISE = "removal.raise"
REMOVAL_DECIDE = "removal.decide"
REMOVAL_TAKE_BACK = "removal.take_back"
REMOVAL_COMPLETE = "removal.complete"
CYLINDER_CAST = "cylinder.cast"
CYLINDER_RECORD = "cylinder.record"
NCR_RAISE = "ncr.raise"
NCR_CLOSE_OUT = "ncr.close_out"
NCR_TAKE_BACK = "ncr.take_back"
NCR_NOT_A_NCR = "ncr.not_a_ncr"
REGISTER_VIEW = "register.view"
ASK = "ask"
NOTIFICATION_ADMIN = "notification.admin"
NOTIFICATION_OWN = "notification.own"
USER_MANAGE = "user.manage"
CORRECTION_UNLOCKED = "correction.unlocked"
CORRECTION_LOCKED = "correction.locked"

ALL_PERMISSIONS = (
    READ,
    POUR_CREATE,
    POUR_MOVE,
    POUR_CALL_OFF,
    POUR_CLOSE,
    POUR_DELETE,
    INSPECTION_RAISE,
    INSPECTION_DECIDE,
    INSPECTION_TAKE_BACK,
    READING_RECORD,
    REMOVAL_RAISE,
    REMOVAL_DECIDE,
    REMOVAL_TAKE_BACK,
    REMOVAL_COMPLETE,
    CYLINDER_CAST,
    CYLINDER_RECORD,
    NCR_RAISE,
    NCR_CLOSE_OUT,
    NCR_TAKE_BACK,
    NCR_NOT_A_NCR,
    REGISTER_VIEW,
    ASK,
    NOTIFICATION_ADMIN,
    NOTIFICATION_OWN,
    USER_MANAGE,
    CORRECTION_UNLOCKED,
    CORRECTION_LOCKED,
)

_COMMON = (READ, REGISTER_VIEW, ASK, NOTIFICATION_OWN, CORRECTION_UNLOCKED)

ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "site_engineer": (
        *_COMMON,
        POUR_CREATE,
        POUR_MOVE,
        POUR_CALL_OFF,
        POUR_CLOSE,
        POUR_DELETE,
        INSPECTION_RAISE,
        READING_RECORD,
        REMOVAL_RAISE,
        REMOVAL_COMPLETE,
        CYLINDER_CAST,
        CYLINDER_RECORD,
        NCR_RAISE,
    ),
    "inspector": (
        *_COMMON,
        INSPECTION_DECIDE,
        INSPECTION_TAKE_BACK,
        NCR_RAISE,
        NCR_NOT_A_NCR,
    ),
    "quality_manager": (
        *_COMMON,
        INSPECTION_DECIDE,
        INSPECTION_TAKE_BACK,
        REMOVAL_DECIDE,
        REMOVAL_TAKE_BACK,
        NCR_RAISE,
        NCR_CLOSE_OUT,
        NCR_TAKE_BACK,
        NCR_NOT_A_NCR,
        CORRECTION_LOCKED,
    ),
    "owner": ALL_PERMISSIONS,
}

ROLES = policy.ROLES

#: Which permission lets a role create a record type (used for unlocked corrections).
CREATE_PERMISSION_BY_RECORD = {
    "pour": POUR_CREATE,
    "inspection": INSPECTION_RAISE,
    "reading": READING_RECORD,
    "removal": REMOVAL_RAISE,
    "cylinder_set": CYLINDER_CAST,
    "cylinder_break": CYLINDER_RECORD,
    "non_conformance": NCR_RAISE,
}


def role_permissions(role: str) -> tuple[str, ...]:
    if role == "owner":
        return ALL_PERMISSIONS
    return ROLE_PERMISSIONS.get(role, ())


def role_may_create(role: str, record_type: str) -> bool:
    permission = CREATE_PERMISSION_BY_RECORD.get(record_type)
    if permission is None:
        return False
    if role == "owner":
        return True
    return permission in ROLE_PERMISSIONS.get(role, ())


def locked_corrector_roles() -> tuple[str, ...]:
    return ("owner", "quality_manager")


def is_locked_corrector(role: str) -> bool:
    return role in locked_corrector_roles()
