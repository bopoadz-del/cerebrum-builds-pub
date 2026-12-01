"""Program Kernel — a content-free program engine.

The engine understands tracks, terms, weeks, sessions, rubric grading, the
calendar, faculty prompts and export. The content (track names, terms, themes,
readings, cases, deliverables, criteria) lives in the domain packs under
``app/factory/standards/domain_packs/executive_programs/``, never in this
package.
"""

from .calendar import (
    SESSION_TEMPLATE,
    Session,
    current_week,
    defense_date,
    deliverable_due,
    sessions,
    week_start,
)
from .export import RestoreError, State, WeekState, backup, markdown, restore
from .modes import MODE_BY_KIND, MODE_TEXT, SessionMode, mode_for_kind
from .prompts import defense_prompt, jury_prompt, session_prompt, term_of, week_of
from .rubric import band, graduated, total, weighted_average
from .schema import (
    Case,
    Criterion,
    Deliverable,
    Reading,
    Rubric,
    Term,
    Track,
    TrackError,
    Week,
    Weights,
    load_track,
)

__all__ = [
    "Reading",
    "Case",
    "Deliverable",
    "Week",
    "Term",
    "Criterion",
    "Rubric",
    "Weights",
    "Track",
    "TrackError",
    "load_track",
    "Session",
    "SessionMode",
    "SESSION_TEMPLATE",
    "MODE_BY_KIND",
    "MODE_TEXT",
    "mode_for_kind",
    "week_start",
    "sessions",
    "current_week",
    "deliverable_due",
    "defense_date",
    "total",
    "band",
    "weighted_average",
    "graduated",
    "session_prompt",
    "defense_prompt",
    "jury_prompt",
    "term_of",
    "week_of",
    "State",
    "WeekState",
    "RestoreError",
    "markdown",
    "backup",
    "restore",
]
