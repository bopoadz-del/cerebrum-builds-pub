"""Faculty prompts: every track word comes from the pack, modes come from code."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.cerebrum_product_kernel.programs import (
    MODE_TEXT,
    SessionMode,
    defense_prompt,
    jury_prompt,
    load_track,
    mode_for_kind,
    session_prompt,
    sessions,
    term_of,
    week_of,
)

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
START = date(2026, 11, 5)


@pytest.fixture(scope="module", params=["coo.v1.yaml", "ceo.v1.yaml"])
def track(request):
    return load_track(PACK_DIR / request.param)


def _session(track, week_no: int, kind: str):
    for session in sessions(START, track.length_weeks):
        if session.week == week_no and session.kind == kind:
            return session
    raise AssertionError(f"no {kind} session in week {week_no}")


def test_session_prompt_carries_this_week(track) -> None:
    week_no = 6
    session = _session(track, week_no, "framework")
    week = week_of(track, week_no)
    term = term_of(track, week_no)
    prompt = session_prompt(track, week_no, session)

    assert track.name in prompt
    assert f"Week {week_no} of {track.length_weeks}" in prompt
    assert term.name in prompt
    assert session.name in prompt
    assert f"{session.minutes} min" in prompt

    assert week.theme in prompt
    assert week.case.title in prompt
    assert week.case.decision_question in prompt
    assert week.deliverable.title in prompt
    assert f"{week.deliverable.pages} page" in prompt
    for reading in week.readings:
        assert reading.title in prompt
        assert reading.author in prompt

    for criterion in track.rubric.criteria:
        assert criterion.name in prompt
        assert criterion.full_marks in prompt

    assert "THIS WEEK" in prompt
    assert "RUBRIC" in prompt
    assert "Start now" in prompt


def test_framework_session_uses_the_lecture_mode(track) -> None:
    session = _session(track, 1, "framework")
    assert mode_for_kind(session.kind) is SessionMode.lecture
    prompt = session_prompt(track, 1, session)
    assert "Mode: LECTURE" in prompt
    assert MODE_TEXT[SessionMode.lecture] in prompt


def test_lab_session_refuses_to_draft_the_deliverable(track) -> None:
    session = _session(track, 3, "lab")
    assert mode_for_kind("lab") is SessionMode.sparring
    prompt = session_prompt(track, 3, session)
    assert "never draft it for me" in prompt
    assert MODE_TEXT[SessionMode.sparring] in prompt


def test_exam_session_grades_five_criteria_at_twenty_each(track) -> None:
    session = _session(track, 4, "exam")
    prompt = session_prompt(track, 4, session)
    assert "20 points each" in prompt
    assert MODE_TEXT[SessionMode.oral_quiz] in prompt


def test_case_class_lecture_and_case_prep_modes_are_distinct(track) -> None:
    texts = {
        MODE_TEXT[mode_for_kind(kind)] for kind in ("framework", "case_prep", "case_class")
    }
    assert len(texts) == 3
    brief = session_prompt(track, 2, _session(track, 2, "case_prep"))
    assert "Mode: BRIEF" in brief
    socratic = session_prompt(track, 2, _session(track, 2, "case_class"))
    assert "Mode: SOCRATIC" in socratic


def test_defense_prompt_names_the_term(track) -> None:
    term = track.terms[2]
    prompt = defense_prompt(track, 3)
    assert track.name in prompt
    assert term.name in prompt
    assert term.outcome in prompt
    assert "Mode: EXAMINER (term defense, 45 minutes)" in prompt
    assert MODE_TEXT[SessionMode.examiner] in prompt


def test_jury_prompt_uses_the_jury_mode(track) -> None:
    prompt = jury_prompt(track)
    assert track.name in prompt
    assert "Mode: JURY" in prompt
    assert MODE_TEXT[SessionMode.jury] in prompt


def test_term_lookup_follows_the_pack_not_a_fixed_four_weeks(track) -> None:
    assert term_of(track, 1).number == 1
    assert term_of(track, 4).number == 1
    assert term_of(track, 5).number == 2
    assert term_of(track, 16).number == 4
    assert week_of(track, 5).number == 5
    assert week_of(track, 16).number == 16
    with pytest.raises(ValueError):
        term_of(track, 17)
    with pytest.raises(ValueError):
        defense_prompt(track, 5)


def test_prompt_contains_no_stray_braces_or_placeholders(track) -> None:
    prompt = session_prompt(track, 2, _session(track, 2, "case_class"))
    assert "{" not in prompt and "}" not in prompt
    assert "None" not in prompt
