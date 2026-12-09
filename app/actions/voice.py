"""Voice: spoken booking/reminder text through the block's offline TTS.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  an outbound call to a network TTS provider in this offline build
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal
from app.references import reference

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "voice"
ENTITY = "voice"
BLOCK_IDS = ["voice"]


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    text = str(data.get("text") or "")
    if not text.strip():
        return {"ok": True, "record": dict(data), "awaiting_input": True, "audio": None}
    operation = str(data.get("operation") or "tts")
    if operation not in ("tts", "stt", "languages"):
        operation = "tts"
    spoken = execute(
        "voice",
        {"text": text, "language": data.get("language") or "en",
         "operation": operation},
        params={"operation": operation, "provider": "mock"},
    )
    if not ok(spoken):
        return {"ok": False, "error": refusal(spoken), "block": "voice"}
    record = {
        "text": text,
        "language": data.get("language"),
        "operation": operation,
        "provider": spoken.get("provider") or "mock",
    }
    return {"ok": True, "record": record,
            "speech_ref": reference(text, data.get("language"), operation, prefix="voice"),
            "audio": {
        "format": spoken.get("format"),
        "audio_base64": spoken.get("audio_base64"),
        "provider": spoken.get("provider"),
    }}
