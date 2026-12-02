"""Offline LLM surface.

The platform runs offline (no provider, no egress). This module is the seam a
deployment with a provider would fill; here it deterministically composes the
program kernel's own prompt text and never invents track content.
"""

from __future__ import annotations

from typing import Any

from app.cerebrum_product_kernel.programs import (
    Track,
    defense_prompt,
    jury_prompt,
    session_prompt,
)


class LLMUnavailable(RuntimeError):
    """No provider is configured: the platform is offline by design."""


def configured() -> bool:
    return False


def compose_session(track: Track, week: int, session: Any) -> str:
    return session_prompt(track, week, session)


def compose_defense(track: Track, term_no: int) -> str:
    return defense_prompt(track, term_no)


def compose_jury(track: Track) -> str:
    return jury_prompt(track)
