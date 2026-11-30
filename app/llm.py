"""Language-model connector.

No model provider was confirmed for this build. When LLM_API_KEY / LLM_MODEL
are configured the helper reports availability; without them every call
raises LlmUnavailable so a caller never receives fabricated prose.
"""

from __future__ import annotations

import os
from typing import Any, Dict


class LlmUnavailable(RuntimeError):
    """No language-model connector is configured."""


def configuration() -> Dict[str, Any]:
    key = (os.getenv("LLM_API_KEY") or "").strip()
    model = (os.getenv("LLM_MODEL") or "").strip()
    return {"configured": bool(key and model), "model": model or None, "provider": "none"}


def available() -> bool:
    return bool(configuration()["configured"])


def assist(prompt: str, context: Dict[str, Any] | None = None) -> Dict[str, Any]:
    if not available():
        raise LlmUnavailable("no language-model connector is configured (LLM_API_KEY, LLM_MODEL)")
    raise LlmUnavailable("the configured model endpoint is not wired in this build")
