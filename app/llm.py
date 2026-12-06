"""Chat-model client, configured entirely by the deploy environment.

Any OpenAI-compatible chat endpoint with tool calling works:

    LLM_BASE_URL, LLM_API_KEY, LLM_MODEL

Nothing is read at import and no key or URL is ever written into the image.
An unconfigured process raises ``LLMNotConfigured`` at call time, which an
HTTP surface turns into 503 naming the missing setting.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional


class LLMNotConfigured(RuntimeError):
    """The deploy environment has not named a model endpoint."""


class LLMError(RuntimeError):
    """The provider answered with an error."""


def _setting(name: str) -> str:
    return (os.getenv(name) or "").strip()


def configured() -> bool:
    return bool(_setting("LLM_BASE_URL") and _setting("LLM_MODEL"))


def missing_settings() -> List[str]:
    return [name for name in ("LLM_BASE_URL", "LLM_MODEL") if not _setting(name)]


def chat(
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    *,
    temperature: float = 0.0,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    if not configured():
        raise LLMNotConfigured(
            "model not configured; set " + ", ".join(missing_settings())
        )
    import httpx

    url = _setting("LLM_BASE_URL").rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    key = _setting("LLM_API_KEY")
    if key:
        headers["Authorization"] = "Bearer " + key
    body: Dict[str, Any] = {
        "model": _setting("LLM_MODEL"),
        "messages": list(messages),
        "temperature": temperature,
    }
    if tools:
        body["tools"] = list(tools)
        body["tool_choice"] = "auto"
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=body, headers=headers)
    if response.status_code >= 400:
        raise LLMError(f"provider HTTP {response.status_code}")
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("choices"), list) or not data["choices"]:
        raise LLMError("provider returned no choices")
    return data["choices"][0].get("message") or {}
