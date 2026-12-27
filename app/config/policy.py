"""Stated product facts read by every check, the page and the README."""

from __future__ import annotations

PRODUCT_NAME = "CON101"

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128

ACCESS_TOKEN_MINUTES = 15
ACCESS_TOKEN_SECONDS = ACCESS_TOKEN_MINUTES * 60

SESSION_DAYS = 30
SESSION_SECONDS = SESSION_DAYS * 24 * 60 * 60

DEFAULT_TIME_ZONE = "UTC"

CONCRETE_TEMP_MIN_C = -5.0
CONCRETE_TEMP_MAX_C = 60.0
AMBIENT_TEMP_MIN_C = -40.0
AMBIENT_TEMP_MAX_C = 60.0

ROLES = ("owner", "site_engineer", "inspector", "quality_manager")
DECIDING_ROLES = ("owner", "inspector", "quality_manager")

INSPECTION_DECIDER_ROLES = ("owner", "inspector", "quality_manager")
REMOVAL_APPROVER_ROLES = ("owner", "quality_manager")
NCR_CLOSE_OUT_APPROVER_ROLES = ("owner", "quality_manager")
NCR_DECIDER_ROLES = ("owner", "inspector", "quality_manager")

PHOTO_REQUIRED_KINDS = ("strength",)
NCR_KINDS = ("inspection", "strength", "workmanship", "other")

EMAIL_CONFIRMATION_GATE = False

NOTIFICATION_CHANNELS = ("smtp", "email", "webhook", "slack")
NOTIFICATION_KINDS = (
    "admin_message",
    "inspection_refused",
    "removal_waiting",
    "break_below_strength",
    "ncr_raised",
    "ncr_closed",
    "password_reset",
)

POUR_STAGES = (
    "planned",
    "inspection_requested",
    "inspection_passed",
    "placed",
    "curing",
    "formwork_removed",
    "closed",
    "called_off",
)
PLACED_STAGES = ("placed", "curing", "formwork_removed")
PRE_PLACEMENT_STAGES = ("planned", "inspection_requested", "inspection_passed")
LOCKED_POUR_STAGES = ("closed", "called_off")

INSPECTION_STATUSES = ("open", "passed", "refused", "not_required")
REMOVAL_STATUSES = ("pending", "approved", "refused", "done")
CYLINDER_SET_STATUSES = ("open", "complete")
CYLINDER_STATUSES = ("pending", "broken", "not_tested")
NCR_STATUSES = ("open", "closed", "not_a_non_conformance", "reapproval_required")

POUR_CORRECTABLE_FIELDS = (
    "reference",
    "element",
    "location",
    "mix",
    "planned_date",
    "placed_at",
    "called_off_reason",
)
INSPECTION_CORRECTABLE_FIELDS = ("element", "stage")
READING_CORRECTABLE_FIELDS = ("taken_at", "point", "concrete_temp_c", "ambient_temp_c")
REMOVAL_CORRECTABLE_FIELDS = ("reason",)
CYLINDER_SET_CORRECTABLE_FIELDS = (
    "cylinder_count",
    "cast_date",
    "required_strength_mpa",
    "break_ages_days",
    "not_tested_reason",
)
CYLINDER_BREAK_CORRECTABLE_FIELDS = ("strength_mpa", "break_date")
NCR_CORRECTABLE_FIELDS = ("requirement", "corrective_action", "kind")
