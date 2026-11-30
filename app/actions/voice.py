"""Speech and language surface for the operator console."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import refusal, success
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "voice"
ENTITY = "voice"
BLOCK_IDS = ["voice"]
BLOCK_DEFAULT_ACTIONS = {"voice": None}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    operation = data.get("operation") or "languages"
    request = {"operation": operation, "text": data.get("transcript") or "",
               "language": data.get("language") or "en"}
    answer = execute("voice", request, action=None)
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "voice refused"))
    unavailable = answer.get("error_kind") == "unavailable" or answer.get("status") == "unavailable"
    inner = answer.get("result") if isinstance(answer.get("result"), dict) else answer
    speech = inner.get("languages") if isinstance(inner, dict) else {}
    result = success(
        CAPABILITY_ID, data,
        operation=operation,
        language=data.get("language") or "en",
        transcript=data.get("transcript"),
        audio_ref=data.get("audio_ref"),
        languages=speech or {},
    )
    if unavailable:
        result["blocks_unavailable"] = ["voice"]
        result["settings"] = ["GTTS_PROVIDER"]
    return result
