"""Formulas the program platform uses.

The platform handles no money and prices nothing. The only quantitative rule
in the kernel is the rubric arithmetic (a weighted average over five 0-20
criterion scores), which is the kernel's own definition -- re-exported here by
address rather than rewritten:

    rubric_weighted_average @ kernel:programs.rubric.weighted_average

Anything else a capability needs would be declared in
``app/formulas/writer_definitions.jsonl`` with its provenance.
"""

from __future__ import annotations

from typing import Sequence

from app.cerebrum_product_kernel.programs import Rubric, Weights, band, total, weighted_average

DEFINITIONS = {
    "rubric_total": "kernel:programs.rubric.total",
    "rubric_band": "kernel:programs.rubric.band",
    "rubric_weighted_average": "kernel:programs.rubric.weighted_average",
}


def rubric_total(scores: Sequence[int | None]) -> int | None:
    return total(scores)


def rubric_band(score: int, rubric: Rubric) -> str:
    return band(score, rubric)


def program_average(
    memo_totals: Sequence[int | None],
    defense_results: Sequence[str],
    capstone_status: str | None,
    weights: Weights,
) -> float | None:
    return weighted_average(memo_totals, defense_results, capstone_status, weights)
