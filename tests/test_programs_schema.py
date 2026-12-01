"""track.v1 schema: the domain packs load, and every closed-schema rule bites."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.cerebrum_product_kernel.programs import Track, TrackError, load_track

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"
PACKS = sorted(PACK_DIR.glob("*.yaml"))

EXPECTED_IDS = {"coo", "ceo"}


def _raw(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _write(tmp_path: Path, doc: dict, name: str = "mutated.v1.yaml") -> Path:
    target = tmp_path / name
    target.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return target


def test_both_packs_are_present() -> None:
    assert PACKS, f"no domain packs found under {PACK_DIR}"
    assert {p.stem.split(".")[0] for p in PACKS} == EXPECTED_IDS


@pytest.mark.parametrize("path", PACKS, ids=lambda p: p.name)
def test_each_pack_loads_as_a_track(path: Path) -> None:
    track = load_track(path)
    assert isinstance(track, Track)
    versions = [value for key, value in track.model_dump(mode="json").items()
                if key.endswith("version")]
    assert versions == ["track.v1"]
    assert path.name.split(".")[0] == track.id, "pack filename and track id disagree"
    assert track.name and track.audience


@pytest.mark.parametrize("path", PACKS, ids=lambda p: p.name)
def test_each_pack_has_the_briefed_shape(path: Path) -> None:
    track = load_track(path)

    assert track.length_weeks == 16
    assert track.hours_per_week == 9

    assert (track.weights.memos, track.weights.defenses, track.weights.capstone) == (60, 20, 20)
    assert track.rubric.bands == {"A": 90, "B": 80, "C": 70, "rewrite_below": 70}
    assert track.rubric.points_each == 20

    assert len(track.rubric.criteria) == 5
    assert all(c.full_marks for c in track.rubric.criteria)
    assert len({c.name for c in track.rubric.criteria}) == 5

    assert len(track.terms) == 4
    for term in track.terms:
        assert len(term.weeks) == 4
        assert term.defense_minutes == 45
        assert term.name and term.outcome

    weeks = [w for term in track.terms for w in term.weeks]
    assert len(weeks) == track.length_weeks == 16
    assert [w.number for w in weeks] == list(range(1, 17))
    for week in weeks:
        assert week.theme
        assert week.readings, f"week {week.number} has no readings"
        assert all(r.title and r.author for r in week.readings)
        assert week.case.title and week.case.decision_question
        assert week.deliverable.pages >= 1
        assert week.deliverable.title and week.deliverable.brief


def test_missing_rubric_is_a_track_error_naming_the_field(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    doc.pop("rubric")
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    assert "rubric" in str(excinfo.value)


def test_weights_must_sum_to_100(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    doc["weights"] = {"memos": 60, "defenses": 20, "capstone": 30}
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    message = str(excinfo.value)
    assert "sum to 100" in message
    assert "weights" in message


def test_week_count_must_match_length_weeks(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    assert doc["length_weeks"] == 16
    doc["terms"][-1]["weeks"] = doc["terms"][-1]["weeks"][:-1]
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    message = str(excinfo.value)
    assert "15 weeks listed" in message
    assert "16" in message


def test_track_error_carries_the_dotted_field_path(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    doc["terms"][0].pop("weeks")
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    assert "terms.0.weeks" in str(excinfo.value)

    doc = _raw(PACKS[0])
    doc["terms"][0]["weeks"][0].pop("theme")
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    assert "terms.0.weeks.0.theme" in str(excinfo.value)


def test_unknown_field_is_refused(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    doc["owner_artefact"] = "should not be here"
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    assert "owner_artefact" in str(excinfo.value)


def test_rubric_needs_exactly_five_criteria(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    doc["rubric"]["criteria"] = doc["rubric"]["criteria"][:4]
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    assert "rubric.criteria" in str(excinfo.value)


def test_deliverable_pages_must_be_at_least_one(tmp_path: Path) -> None:
    doc = _raw(PACKS[0])
    doc["terms"][0]["weeks"][0]["deliverable"]["pages"] = 0
    with pytest.raises(TrackError) as excinfo:
        load_track(_write(tmp_path, doc))
    assert "pages" in str(excinfo.value)
