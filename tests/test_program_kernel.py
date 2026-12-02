"""Program kernel: schema, calendar, rubric, modes, prompts and export.

Every input is built from the installed domain packs (data), never from a
content literal in this file.
"""

from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest
import yaml

from app.cerebrum_product_kernel.programs import (
    MODE_BY_KIND,
    MODE_TEXT,
    SESSION_TEMPLATE,
    SessionMode,
    TrackError,
    band,
    current_week,
    graduated,
    load_track,
    markdown,
    restore,
    session_prompt,
    sessions,
    total,
    weighted_average,
)
from app.cerebrum_product_kernel.programs.export import RestoreError, State, backup
from app.action_support import PACK_DIR, load_packs, pack_paths

PACKS = pack_paths()


def _first_pack_document() -> dict:
    return yaml.safe_load(PACKS[0].read_text(encoding="utf-8"))


def _write(tmp_path, document: dict, name: str = "mutated.v1.yaml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return path


def test_both_packs_load_through_load_track():
    tracks = load_packs()
    assert len(tracks) == len(PACKS) >= 2
    for track in tracks:
        assert track.schema_version == "track.v1"
        assert sum(len(term.weeks) for term in track.terms) == track.length_weeks
        assert len(track.rubric.criteria) == 5
        assert track.weights.memos + track.weights.defenses + track.weights.capstone == 100


def test_missing_rubric_raises_track_error_with_field_path(tmp_path):
    document = _first_pack_document()
    del document["rubric"]
    with pytest.raises(TrackError) as caught:
        load_track(_write(tmp_path, document))
    assert "rubric" in str(caught.value)


def test_weights_summing_to_110_raise_track_error(tmp_path):
    document = _first_pack_document()
    document["weights"] = {"memos": 60, "defenses": 30, "capstone": 20}
    with pytest.raises(TrackError) as caught:
        load_track(_write(tmp_path, document))
    assert "100" in str(caught.value)


def test_fifteen_weeks_against_length_sixteen_raises_track_error(tmp_path):
    document = _first_pack_document()
    document["terms"][-1]["weeks"].pop()
    with pytest.raises(TrackError) as caught:
        load_track(_write(tmp_path, document))
    assert "16" in str(caught.value)


def test_calendar_offsets_are_the_six_session_template():
    expected_offsets = {offset for offset, _, _ in SESSION_TEMPLATE}
    assert expected_offsets == {0, 1, 2, 4, 5, 6}
    assert 3 not in expected_offsets
    minutes = {kind: mins for _, kind, mins in SESSION_TEMPLATE}
    assert minutes["framework"] == 90
    assert minutes["case_prep"] == 60
    assert minutes["case_class"] == 120
    assert minutes["lab"] == 90
    assert minutes["exam"] == 60
    assert [m for k, m in minutes.items() if k == "lab"] == [90]


def test_thursday_and_monday_starts_give_the_same_offsets():
    thursday = date(2026, 11, 5)
    monday = date(2026, 11, 2)
    a = sessions(thursday, 16)
    b = sessions(monday, 16)
    assert [s.offset for s in a] == [s.offset for s in b]
    assert [s.kind for s in a] == [s.kind for s in b]
    week_one = [s.date for s in a if s.week == 1]
    assert week_one == [
        date(2026, 11, 5),
        date(2026, 11, 6),
        date(2026, 11, 7),
        date(2026, 11, 9),
        date(2026, 11, 10),
        date(2026, 11, 11),
    ]


def test_sixteen_weeks_is_ninety_six_sessions():
    rows = sessions(date(2026, 1, 5), 16)
    assert len(rows) == 96
    assert len(rows) == 16 * len(SESSION_TEMPLATE)
    assert {row.offset for row in rows} == {0, 1, 2, 4, 5, 6}


def test_current_week_bounds():
    start = date(2026, 1, 5)
    assert current_week(start, date(2025, 12, 31), 16) == 0
    assert current_week(start, date(2026, 1, 5), 16) == 1
    assert current_week(start, date(2026, 4, 20), 16) == 16
    assert current_week(start, date(2026, 4, 27), 16) == 17


def test_rubric_bands_and_missing_scores():
    track = load_packs()[0]
    assert total([18, 19, 20, 17, 16]) == 90
    assert band(90, track.rubric) == "A"
    assert band(75, track.rubric) == "C"
    assert total([18, None, 20, 17, 16]) is None
    with pytest.raises(ValueError):
        total([18, 19, 20, 17, 21])


def test_weighted_average_is_hand_checked_and_graduation_needs_a_passed_defense():
    track = load_packs()[0]
    average = weighted_average([90, 80], ["PASS"], "ACCEPT", track.weights)
    # memos average 85 at 60%, defense 100 at 20%, capstone 100 at 20%
    assert average == pytest.approx((85 * 60 + 100 * 20 + 100 * 20) / 100)
    assert graduated(average, ["PASS"], "ACCEPT", track.rubric) is True
    assert graduated(weighted_average([90, 80], ["FAIL"], "ACCEPT", track.weights),
                     ["FAIL"], "ACCEPT", track.rubric) is False


def test_modes_map_every_session_kind_to_a_mode_paragraph():
    assert set(MODE_BY_KIND) == {kind for _, kind, _ in SESSION_TEMPLATE}
    assert len(SessionMode) == 7
    assert len(MODE_TEXT) == 7
    for kind, mode in MODE_BY_KIND.items():
        assert mode in MODE_TEXT
        assert MODE_TEXT[mode].strip()


def test_session_prompt_carries_the_week_material_and_the_mode():
    track = load_packs()[0]
    week_one = track.terms[0].weeks[0]
    session = sessions(date(2026, 1, 5), 1)[0]
    prompt = session_prompt(track, 1, session)
    assert week_one.theme in prompt
    assert week_one.case.title in prompt
    assert week_one.case.decision_question in prompt
    for criterion in track.rubric.criteria:
        assert criterion.name in prompt
    assert MODE_TEXT[MODE_BY_KIND[session.kind]] in prompt
    assert "Start now with the first item of this session." in prompt
    assert f"Week 1 of {track.length_weeks}" in prompt


def test_lab_prompt_carries_the_refusal_instruction():
    track = load_packs()[0]
    lab = [s for s in sessions(date(2026, 1, 5), 1) if s.kind == "lab"][0]
    prompt = session_prompt(track, 1, lab)
    assert "never draft it for me" in prompt


def test_exam_prompt_carries_the_points_line():
    track = load_packs()[0]
    exam = [s for s in sessions(date(2026, 1, 5), 1) if s.kind == "exam"][0]
    prompt = session_prompt(track, 1, exam)
    assert "20 points each" in prompt


def test_no_prompt_carries_another_tracks_name():
    tracks = load_packs()
    assert len(tracks) >= 2
    first, second = tracks[0], tracks[1]
    prompt = session_prompt(first, 1, sessions(date(2026, 1, 5), 1)[0])
    assert second.name not in prompt
    # The only occurrence of the track's own name is the header line.
    assert prompt.count(first.name) == 1


def test_export_markdown_backup_and_restore():
    track = load_packs()[0]
    state = State(track=track.id, start="2026-01-05", data={})
    document = markdown(track, state)
    assert track.name in document
    for term in track.terms:
        for week in term.weeks:
            assert "## Week %d" % week.number in document
    blob = backup(state)
    restored = restore(blob)
    assert restored.track == state.track
    assert restored.start == state.start
    with pytest.raises(RestoreError):
        restore('{"track": "x", "start": "2026-01-05", "weeks": {}}')
