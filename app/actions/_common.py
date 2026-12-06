"""Helpers shared by capability handlers (no dispatch import: each handler
imports app.dispatch.execute itself so the writer probe can patch it)."""

from __future__ import annotations

from typing import Any, Dict, Optional


def block_failure(answer: Any) -> Optional[str]:
    if answer is None:
        return "block returned no answer"
    if not isinstance(answer, dict):
        return None
    if answer.get("ok") is False:
        return str(answer.get("error") or "block refused")
    if answer.get("status") == "error":
        return str(answer.get("error") or answer.get("message") or "block failed")
    return None


def fail(answer: Any) -> Dict[str, Any]:
    return {
        "ok": False,
        "error": block_failure(answer) or "block failed",
        "error_kind": "block_failed",
    }
