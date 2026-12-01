"""Faculty prompts for the Program Kernel.

The rules-of-the-room paragraph and the mode text are faculty behaviour and
live in code; every track word — name, term, theme, reading, case, decision
question, deliverable, rubric criterion — is read from the :class:`Track` model,
never written as a literal.
"""

from __future__ import annotations

from .calendar import Session
from .modes import MODE_TEXT, SessionMode, mode_for_kind
from .schema import Term, Track, Week

_RULES = (
    "You are faculty, case instructor and examiner for an executive program "
    "run on the case method. Everything applies to MY company, not a textbook "
    "one. Executive level, no basics unless asked. Agreement is not teaching: "
    "push back hard."
)


def term_of(track: Track, week_no: int) -> Term:
    """The term holding program week ``week_no`` (1-indexed).

    Terms are looked up by their cumulative week counts, so a track may give
    its terms unequal lengths.
    """
    if week_no < 1 or week_no > track.length_weeks:
        raise ValueError(
            f"week {week_no} outside a {track.length_weeks}-week program"
        )
    seen = 0
    for term in track.terms:
        seen += len(term.weeks)
        if week_no <= seen:
            return term
    raise ValueError(f"week {week_no} is not covered by any term")  # pragma: no cover


def week_of(track: Track, week_no: int) -> Week:
    """The :class:`Week` document for program week ``week_no`` (1-indexed)."""
    if week_no < 1 or week_no > track.length_weeks:
        raise ValueError(
            f"week {week_no} outside a {track.length_weeks}-week program"
        )
    seen = 0
    for term in track.terms:
        if week_no <= seen + len(term.weeks):
            return term.weeks[week_no - seen - 1]
        seen += len(term.weeks)
    raise ValueError(f"week {week_no} is not covered by any term")  # pragma: no cover


def _readings_line(week: Week) -> str:
    return "; ".join(f"{r.title} \u2014 {r.author}" for r in week.readings)


def session_prompt(track: Track, week_no: int, session: Session) -> str:
    """The faculty prompt for one session of one week of one track."""
    term = term_of(track, week_no)
    week = week_of(track, week_no)
    pages = week.deliverable.pages
    pages_plural = "s" if pages > 1 else ""
    mode = mode_for_kind(session.kind)

    lines = [
        f"FACULTY SESSION \u2014 {track.name}",
        (
            f"Week {week_no} of {track.length_weeks} \u00b7 Term {term.number}: "
            f"{term.name} \u00b7 Session: {session.name} ({session.minutes} min)"
        ),
        "",
        _RULES,
        "",
        "THIS WEEK",
        f"Theme: {week.theme}",
        f"Readings: {_readings_line(week)}",
        f"Case: {week.case.title}",
        f"Decision question: {week.case.decision_question}",
        (
            f"Deliverable: {week.deliverable.title} "
            f"({pages} page{pages_plural}) \u2014 {week.deliverable.brief}"
        ),
        "",
        MODE_TEXT[mode],
        "",
        f"RUBRIC ({track.rubric.points_each} points each)",
    ]
    lines.extend(f"- {c.name}: {c.full_marks}" for c in track.rubric.criteria)
    lines.append("")
    lines.append("Start now with the first item of this session.")
    return "\n".join(lines)


def defense_prompt(track: Track, term_no: int) -> str:
    """The term-defense prompt for term ``term_no`` (1-indexed)."""
    if term_no < 1 or term_no > len(track.terms):
        raise ValueError(f"term {term_no} outside a {len(track.terms)}-term program")
    term = track.terms[term_no - 1]
    return "\n".join(
        [
            f"FACULTY SESSION \u2014 {track.name}",
            f"Term {term.number} defense: {term.name}",
            "",
            f"Term outcome: {term.outcome}",
            f"Defense slot: {term.defense_minutes} minutes",
            "",
            MODE_TEXT[SessionMode.examiner],
        ]
    )


def jury_prompt(track: Track) -> str:
    """The capstone jury prompt for a track."""
    return "\n".join(
        [
            f"FACULTY SESSION \u2014 {track.name}",
            "Capstone jury",
            "",
            MODE_TEXT[SessionMode.jury],
        ]
    )
