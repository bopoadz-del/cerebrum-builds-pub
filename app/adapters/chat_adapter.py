"""Model chat when KIMI_API_KEY or MOONSHOT_API_KEY is configured; honest fallback otherwise."""
from __future__ import annotations

from typing import Any

from app import config

try:
    import requests  # type: ignore
except Exception:  # noqa: BLE001
    requests = None


def configured() -> bool:
    kimi, moon = config.chat_api_key()
    return bool(kimi or moon)


def model_name() -> str:
    kimi, moon = config.chat_api_key()
    if kimi:
        return "kimi"
    if moon:
        return "moonshot"
    return "deterministic"


def ask(question: str, context: list[dict[str, Any]], deterministic_answer: str) -> dict[str, Any]:
    """Use the configured chat model; any failure returns the deterministic record answer."""
    kimi, moon = config.chat_api_key()
    key = kimi or moon
    if not key:
        return {"answer": deterministic_answer, "model": "deterministic", "configured": False}
    if requests is None:
        return {"answer": deterministic_answer, "model": "deterministic-fallback", "configured": True, "error": "requests is not installed"}
    endpoint = "https://api.moonshot.cn/v1/chat/completions"
    prompt = (
        "Answer only from the product records supplied. If the records do not contain the answer, start with 'I do not know' "
        "and list what can be asked. Keep citations from the records.\n\n"
        f"Question: {question}\n\nRecords:\n" + "\n".join(str(c) for c in context[:40])
    )
    try:
        response = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": "moonshot-v1-8k",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            },
            timeout=15,
        )
        if response.status_code == 200:
            data = response.json()
            text = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            if text:
                return {"answer": text, "model": model_name(), "configured": True}
        return {"answer": deterministic_answer, "model": "deterministic-fallback", "configured": True, "error": f"HTTP {response.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"answer": deterministic_answer, "model": "deterministic-fallback", "configured": True, "error": type(exc).__name__}
