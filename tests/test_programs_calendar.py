"""Program calendar: week alignment, session template, deadlines, bounds."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.cerebrum_product_kernel.programs import (
    SESSION_TEMPLATE,
    current_week,
    defense_date,
    deliverable_due,
    sessions,
    week_start,
)

# A Thursday and the Monday of the same week: the session shape must not depend
# on which weekday a track is anchored to.
THURSDAY_START = date(2026, 11, 5)
MONDAY_START = date(2026, 11, 2)


def test_week_start_is_seven_day_arithmetic() -> None:
    assert week_start(THURSDAY_START, 1) == THURSDAY_START
    assert week_start(THURSDAY_START, 2) == THURSDAY_START + timedelta(days=7)
    assert week_start(THURSDAY_START, 16) == THURSDAY_START + timedelta(days=105)


def test_thursday_start_puts_week_one_sessions_on_the_expected_dates() -> None:
    week_one = [s for s in sessions(THURSDAY_START, 1)]
    assert [s.date for s in week_one] == [
        date(2026, 11, 5),
        date(2026, 11, 6),
        date(2026, 11, 7),
        date(2026, 11, 9),
        date(2026, 11, 10),
        date(2026, 11, 11),
    ]
    assert [s.offset for s in week_one] == [0, 1, 2, 4, 5, 6]
    assert [s.name for s in week_one] == [
        "Framework",
        "Case prep",
        "Case class",
        "Lab 1",
        "Lab 2",
        "Exam and grade",
    ]
    assert all(s.name for s in week_one)
    assert [(s.kind, s.minutes) for s in week_one] == [
        ("framework", 90),
        ("case_prep", 60),
        ("case_class", 120),
        ("lab", 90),
        ("lab", 90),
        ("exam", 60),
    ]


def test_monday_start_has_the_same_session_offsets() -> None:
    thursday = [(s.week, s.kind, s.offset, s.minutes) for s in sessions(THURSDAY_START, 16)]
    monday = [(s.week, s.kind, s.offset, s.minutes) for s in sessions(MONDAY_START, 16)]
    assert thursday == monday

    thursday_dates = [s.date for s in sessions(THURSDAY_START, 16)]
    monday_dates = [s.date for s in sessions(MONDAY_START, 16)]
    assert [d - m for d, m in zip(thursday_dates, monday_dates)] == [
        timedelta(days=3)
    ] * len(thursday_dates)


def test_sixteen_weeks_is_ninety_six_sessions_and_never_offset_three() -> None:
    all_sessions = sessions(THURSDAY_START, 16)
    assert len(all_sessions) == 96
    assert len(SESSION_TEMPLATE) == 6
    assert 3 not in {s.offset for s in all_sessions}
    assert [s.week for s in all_sessions] == sorted(s.week for s in all_sessions)
    assert {s.week for s in all_sessions} == set(range(1, 17))
    assert all(0 <= s.offset <= 6 for s in all_sessions)


def test_deliverable_is_due_on_week_day_five() -> None:
    for week_no in (1, 2, 16):
        due = deliverable_due(THURSDAY_START, week_no)
        assert due == week_start(THURSDAY_START, week_no) + timedelta(days=5)
    assert deliverable_due(THURSDAY_START, 1) == date(2026, 11, 10)


def test_defense_is_on_week_day_six_of_the_closing_week() -> None:
    for last_week in (4, 8, 16):
        assert defense_date(THURSDAY_START, last_week) == week_start(
            THURSDAY_START, last_week
        ) + timedelta(days=6)
    assert defense_date(THURSDAY_START, 4) == date(2026, 12, 2)


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 11, 4), 0),
        (date(2026, 11, 5), 1),
        (date(2026, 11, 11), 1),
        (date(2026, 11, 12), 2),
        (date(2027, 2, 25), 17),
        (date(2027, 3, 1), 17),
    ],
)
def test_current_week_bounds(today: date, expected: int) -> None:
    assert current_week(THURSDAY_START, today, 16) == expected


def test_current_week_is_zero_before_and_seventeen_after() -> None:
    assert current_week(THURSDAY_START, date(2020, 1, 1), 16) == 0
    assert current_week(THURSDAY_START, date(2030, 1, 1), 16) == 17
