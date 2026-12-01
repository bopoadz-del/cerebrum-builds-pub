"""Rubric scoring: totals, bands from the pack's own thresholds, weighting, gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.cerebrum_product_kernel.programs import (
    Rubric,
    band,
    graduated,
    load_track,
    total,
    weighted_average,
)

ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / "app" / "factory" / "standards" / "domain_packs" / "executive_programs"


@pytest.fixture(scope="module")
def pack():
    return load_track(PACK_DIR / "coo.v1.yaml")


def test_scores_sum_to_ninety_and_band_a(pack) -> None:
    scores = [18, 19, 20, 17, 16]
    assert sum(scores) == 90
    assert total(scores) == 90
    assert band(90, pack.rubric) == "A"


def test_seventy_five_is_band_c(pack) -> None:
    scores = [15, 15, 15, 15, 15]
    assert total(scores) == 75
    assert band(75, pack.rubric) == "C"


def test_any_missing_score_makes_the_total_none(pack) -> None:
    assert total([18, None, 20, 17, 16]) is None
    assert total([None] * 5) is None
    assert total([]) == 0


def test_score_outside_zero_to_twenty_is_a_data_error() -> None:
    with pytest.raises(ValueError):
        total([21, 18, 18, 18, 18])
    with pytest.raises(ValueError):
        total([-1, 18, 18, 18, 18])


def test_bands_follow_the_rubric_not_literals() -> None:
    rubric = Rubric.model_validate(
        {
            "points_each": 20,
            "bands": {"A": 95, "B": 85, "C": 75, "rewrite_below": 75},
            "criteria": [
                {"name": f"c{i}", "full_marks": "full marks"} for i in range(5)
            ],
        }
    )
    assert band(95, rubric) == "A"
    assert band(94, rubric) == "B"
    assert band(85, rubric) == "B"
    assert band(84, rubric) == "C"
    assert band(75, rubric) == "C"
    assert band(74, rubric) == "rewrite"


def test_bands_must_carry_all_four_thresholds() -> None:
    with pytest.raises(ValueError):
        Rubric.model_validate(
            {
                "points_each": 20,
                "bands": {"A": 90, "B": 80, "C": 70},
                "criteria": [
                    {"name": f"c{i}", "full_marks": "full marks"} for i in range(5)
                ],
            }
        )


def test_weighted_average_is_hand_checkable(pack) -> None:
    weights = pack.weights
    assert (weights.memos, weights.defenses, weights.capstone) == (60, 20, 20)

    # memos average (90 + 80) / 2 = 85; defenses 100 and 0 -> 50; capstone ACCEPT -> 100
    # (85*60 + 50*20 + 100*20) / 100 = (5100 + 1000 + 2000) / 100 = 81.0
    average = weighted_average([90, 80], ["PASS", "FAIL"], "ACCEPT", weights)
    assert average == pytest.approx(81.0)


def test_weighted_average_renormalises_over_what_is_graded(pack) -> None:
    # only memos graded: 70 and 90 -> 80, weight 60 over 60 -> 80.0
    assert weighted_average([70, 90], [], None, pack.weights) == pytest.approx(80.0)
    # nothing graded -> None
    assert weighted_average([None, None], [], None, pack.weights) is None
    # REVISE capstone scores 0: (90*60 + 0*20) / 80 = 67.5
    assert weighted_average([90], [], "REVISE", pack.weights) == pytest.approx(67.5)


def test_graduation_needs_all_three_conditions(pack) -> None:
    assert graduated(85.0, ["PASS", "PASS", "PASS", "PASS"], "ACCEPT", pack.rubric) is True
    assert graduated(80.0, ["PASS", "PASS", "PASS", "PASS"], "ACCEPT", pack.rubric) is True
    # one failed defense sinks a strong average
    assert graduated(96.0, ["PASS", "FAIL", "PASS", "PASS"], "ACCEPT", pack.rubric) is False
    # no defense at all is not a pass
    assert graduated(96.0, [], "ACCEPT", pack.rubric) is False
    # an accepted capstone cannot buy back a weak average
    assert graduated(79.9, ["PASS", "PASS", "PASS", "PASS"], "ACCEPT", pack.rubric) is False
    # a revise verdict on the capstone is not a pass
    assert graduated(90.0, ["PASS", "PASS", "PASS", "PASS"], "REVISE", pack.rubric) is False
    assert graduated(90.0, ["PASS", "PASS", "PASS", "PASS"], None, pack.rubric) is False
    assert graduated(None, ["PASS", "PASS", "PASS", "PASS"], "ACCEPT", pack.rubric) is False
