"""Adapter over the pulled chat block: phrase only from already-permitted rows, with own-wording fallback."""

from __future__ import annotations

import concurrent.futures
import json
import os
from typing import Any

from factory_stamped.store_blocks import run

from app.config import settings


def _has_provider() -> bool:
    return bool((os.getenv("KIMI_API_KEY") or os.getenv("MOONSHOT_API_KEY") or "").strip())


def phrase(question: str, rows: list[dict[str, Any]], fallback: str) -> dict[str, Any]:
    """Call the chat block only with rows the product already fetched and allowed; never on an empty match."""
    if not rows:
        return {"text": fallback, "provider": "product"}
    if not _has_provider():
        return {"text": fallback, "provider": "own_wording"}
    context = json.dumps(rows, ensure_ascii=False, default=str)[:12000]
    system_prompt = (
        "You phrase an answer for CON101 using only the records supplied as context. "
        "Never invent a record, a figure or a source. Name the pour reference and record reference "
        "for every fact you state. If the context is insufficient, say so plainly."
    )
    message = f"Question: {question}\n\nPermitted records (JSON):\n{context}\n\nDraft from the product:\n{fallback}"
    timeout = max(0.1, float(settings.chat_timeout_seconds()))

    def call() -> dict[str, Any]:
        return run(
            "chat",
            input={
                "message": message,
                "use_rag": False,
                "system_prompt": system_prompt,
            },
        )

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(call)
    try:
        result = future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        future.cancel()
        return {"text": fallback, "provider": "own_wording", "note": "model timed out"}
    except Exception:  # noqa: BLE001 - provider failure falls back to the product's own wording
        return {"text": fallback, "provider": "own_wording"}
    finally:
        executor.shutdown(wait=False)
    if not isinstance(result, dict) or result.get("status") == "error":
        return {"text": fallback, "provider": "own_wording"}
    text = result.get("text") or result.get("result", {}).get("text") if isinstance(result.get("result"), dict) else result.get("text")
    if not isinstance(text, str) or not text.strip():
        return {"text": fallback, "provider": "own_wording"}
    return {"text": text.strip(), "provider": result.get("provider") or "chat"}
