"""Program calendar: the session template and the date arithmetic.

The session template, the six-sessions-a-week shape and the offset rules below
are the engine's own. Nothing here is track content.

A program week is anchored on *week day 0*: ``week_start(start, n)`` is the
date the n-th program week begins. A track's ``start`` may be any weekday;
every session and every deadline is an offset from that anchor, so a Thursday
start and a Monday start produce the same week shape.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

#: (offset-days-from-week-start, kind, minutes) — six sessions per program week.
#: Offset 3 is deliberately empty: the mid-week reading day carries no session.
SESSION_TEMPLATE = (
    (0, "framework", 90),
    (1, "case_prep", 60),
    (2, "case_class", 120),
    (4, "lab", 90),
    (5, "lab", 90),
    (6, "exam", 60),
)

_KIND_NAME = {
    "framework": "Framework",
    "case_prep": "Case prep",
    "case_class": "Case class",
    "exam": "Exam and grade",
}


@dataclass(frozen=True)
class Session:
    week: int
    kind: str
    offset: int
    minutes: int
    date: date
    name: str


def week_start(start: date, n: int) -> date:
    """The first day (week day 0) of program week ``n`` (1-indexed)."""
    return start + timedelta(days=7 * (n - 1))


def sessions(start: date, length_weeks: int) -> list[Session]:
    """Every session of the program, week by week, with concrete dates."""
    out: list[Session] = []
    for week in range(1, length_weeks + 1):
        ws = week_start(start, week)
        lab_index = 0
        for offset, kind, minutes in SESSION_TEMPLATE:
            if kind == "lab":
                lab_index += 1
                name = f"Lab {lab_index}"
            else:
                name = _KIND_NAME[kind]
            out.append(
                Session(
                    week=week,
                    kind=kind,
                    offset=offset,
                    minutes=minutes,
                    date=ws + timedelta(days=offset),
                    name=name,
                )
            )
    return out


def deliverable_due(start: date, week_no: int) -> date:
    """The due date of week ``week_no``'s deliverable.

    The engine's rule: week day 5 — the day before the week's exam session, so
    a memo is written before it is graded, in the exam session that closes the
    same week. (Week day 5 also carries the week's second lab; the two overlap
    by design, which is why the deliverable is an evening's work and not a
    further one.)
    """
    return week_start(start, week_no) + timedelta(days=5)


def defense_date(start: date, term_last_week: int) -> date:
    """The date of a term defense, given the term's *last program week*.

    The engine's rule: week day 6 of the term's closing week — the final day of
    the term — so a defense closes the term it examines and never spills into
    the next one.
    """
    return week_start(start, term_last_week) + timedelta(days=6)


def current_week(start: date, today: date, length_weeks: int) -> int:
    """``0`` before the program starts, ``length_weeks + 1`` after it ends."""
    diff = (today - start).days
    if diff < 0:
        return 0
    n = diff // 7 + 1
    return n if n <= length_weeks else length_weeks + 1
