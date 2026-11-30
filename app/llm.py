"""LLM access is optional and refused when no provider is configured."""

from __future__ import annotations

import os


class LLMUnavailable(RuntimeError):
    pass


def configured_provider() -> str:
    for env in ("DEEPSEEK_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"):
        if (os.environ.get(env) or "").strip():
            return env
    raise LLMUnavailable("no LLM provider key is configured")


def summarise(text: str, limit: int = 400) -> str:
    configured_provider()
    clean = " ".join(str(text or "").split())
    return clean[:limit]
