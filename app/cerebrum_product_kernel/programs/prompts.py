"""Program kernel prompts.

Re-export of the sealed engine implementation (see
``vendor/cerebrum/blocks/program_engine/prompts.py``); structure only, no
track content.
"""

from vendor.cerebrum.blocks.program_engine.prompts import (  # noqa: F401
    defense_prompt,
    jury_prompt,
    session_prompt,
)

__all__ = [
    "defense_prompt",
    "jury_prompt",
    "session_prompt",
]
