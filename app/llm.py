"""Local LLM adapter.

No provider is wired for this prototype.  A caller that needs a model gets a
typed refusal naming the setting that is missing, never a fabricated answer.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List


class LLMUnavailable(RuntimeError):
    pass


def configured() -> bool:
    return bool((os.getenv("LLM_BASE_URL") or "").strip())


def complete(prompt: str, context: List[str] | None = None) -> Dict[str, Any]:
    if not configured():
        raise LLMUnavailable("no LLM provider configured (LLM_BASE_URL)")
    raise LLMUnavailable("LLM transport not enabled in this prototype")
