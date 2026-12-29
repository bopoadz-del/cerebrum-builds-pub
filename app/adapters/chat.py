"""The chat block: only the model call over product-selected record passages."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run
from .. import config


def phrase(system_prompt: str, prompt: str) -> dict[str, Any]:
    if not config.kimi_api_key():
        return {"ok": False, "text": None, "error": "no model key is set"}
    try:
        result = run("chat", input={"text": prompt, "use_rag": False}, system_prompt=system_prompt)
    except Exception as exc:
        return {"ok": False, "text": None, "error": str(exc)}
    if not isinstance(result, dict) or not isinstance(result.get("text"), str) or not result["text"].strip():
        return {"ok": False, "text": None, "error": "the model gave no sentence"}
    return {"ok": True, "text": result["text"].strip(), "provider": result.get("provider")}
