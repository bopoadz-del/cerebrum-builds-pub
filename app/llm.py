"""LLM access for Stock List.

Stock List has no generative surface: it stores items, changes a quantity and
lists items below their reorder level. There is no answer to synthesise, so no
model is configured or called. The module exists so an operator can see that
absence is a product decision rather than a missing dependency, and any caller
that reaches for a model fails loudly instead of inventing text.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


class LLMNotConfigured(RuntimeError):
    """This product does not use a language model."""


def available() -> bool:
    return False


def complete(prompt: str, **kwargs: Any) -> Dict[str, Any]:
    raise LLMNotConfigured(
        "Stock List has no generative surface; %s was not sent to a model" % repr(prompt)[:80]
    )


def status() -> Dict[str, Any]:
    return {
        "configured": False,
        "reason": "the brief defines three deterministic stock operations and no model output",
    }
