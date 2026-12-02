"""Program Kernel — the engine behind any structured executive program.

Structure only: track schema, the six-session week calendar, the 5x20 rubric,
the seven faculty modes, prompt assembly and export. Program content (track
names, themes, readings, cases, questions, deliverables) is data loaded at run
time from a track.v1 YAML document under the domain packs -- never code.

The implementation is the sealed Store kernel mirrored under
``vendor.cerebrum.blocks.program_engine`` (the same code the ``program_engine``
block re-exports). This package is the product-facing API: it re-exports that
API and adds nothing hardwired.

Namespace: ``app.cerebrum_product_kernel.programs``.
"""

from __future__ import annotations

from .calendar import SESSION_TEMPLATE, Session, current_week, sessions, week_start
from .export import RestoreError, State, WeekState, backup, markdown, restore
from .modes import MODE_BY_KIND, MODE_TEXT, SessionMode, mode_for_kind
from .prompts import defense_prompt, jury_prompt, session_prompt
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
    "total",
    "band",
    "weighted_average",
    "graduated",
    "session_prompt",
    "defense_prompt",
    "jury_prompt",
    "State",
    "WeekState",
    "RestoreError",
    "markdown",
    "backup",
    "restore",
]
