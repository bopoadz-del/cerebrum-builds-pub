"""LLM access.

No model provider is configured for this offline platform, so a request that
would need one refuses loudly instead of returning a fabricated answer.
"""

from __future__ import annotations

import os
from typing import Any, Dict


class LLMUnavailable(RuntimeError):
    pass


def provider() -> str:
    return (os.getenv("LLM_PROVIDER") or "").strip()


def available() -> bool:
    return bool(provider())


def answer(prompt: str, context: Any = None) -> Dict[str, Any]:
    if not available():
        raise LLMUnavailable("no LLM provider configured (LLM_PROVIDER)")
    raise LLMUnavailable("no LLM transport is wired for provider %s" % provider())
