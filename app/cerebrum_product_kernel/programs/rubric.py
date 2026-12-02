"""Program kernel rubric.

Re-export of the sealed engine implementation (see
``vendor/cerebrum/blocks/program_engine/rubric.py``); structure only, no
track content.
"""

from vendor.cerebrum.blocks.program_engine.rubric import (  # noqa: F401
    band,
    graduated,
    total,
    weighted_average,
)

__all__ = [
    "band",
    "graduated",
    "total",
    "weighted_average",
]
