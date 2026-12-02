"""Block invocation contracts: the action each block declares, and how a
block's answer is read.

The defaults are transcribed from each vendored block's own contract -- its
``block.json`` action/operation default, else the default its code declares.
Nothing here is domain content.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

BLOCK_DEFAULT_ACTIONS: dict[str, str] = {
    "audit": "log",
    "auth": "validate",
    "email": "send",
    "storage": "store",
    "team": "create_team",
    "validation": "validate_pipeline",
    "version": "publish_version",
    "microsoft_365": "status",
}
#: Blocks with no action/operation input take none (their run() reads input only).
NO_ACTION_BLOCKS = frozenset(
    {"code", "education_v2", "google_drive", "image", "ocr", "onedrive", "pdf", "web", "program_engine"}
)

#: Phrases a block uses when it cannot run because the deployment has not
#: configured it. These are declared unavailability, not a domain refusal.
_UNAVAILABLE_HINTS = (
    "not configured",
    "no google credentials",
    "not authenticated",
    "no onedrive credentials",
    "api key not configured",
    "set google_",
    "set onedrive_",
    "unconfigured",
    "unavailable",
    "offline",
    "network is unreachable",
    "temporary failure in name resolution",
    "no such file or directory",
    "file not found",
    "a url is required",
    "file_path or url",
    "no image provided",
    "no pdf provided",
    "no document provided",
    "input validation failed",
    "permission denied",
    "connection refused",
    "all connection attempts failed",
    "connect error",
    "name or service not known",
    "network is unreachable",
    "operation not permitted",
)


def default_action(block_id: str) -> str | None:
    return BLOCK_DEFAULT_ACTIONS.get(block_id)


def action_kwargs(block_id: str) -> dict[str, Any]:
    action = default_action(block_id)
    return {"action": action} if action else {}


def is_unavailable_text(text: str) -> bool:
    lowered = (text or "").lower()
    return any(hint in lowered for hint in _UNAVAILABLE_HINTS)


def interpret(block_id: str, result: Any) -> dict[str, Any]:
    """Read one block answer as success / unavailable / error.

    A typed error envelope the block returned is an error (fail closed); a
    missing deployment input or configuration is a declared unavailability the
    capability reports as ``blocks_unavailable`` while still doing its own
    work.
    """
    if not isinstance(result, dict):
        return {"status": "error", "block": block_id, "detail": "block returned a non-object"}
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed") or result.get("ok") is False:
        return {
            "status": "error",
            "block": block_id,
            "detail": str(result.get("error") or result.get("result") or "block failed"),
        }
    if result.get("error_kind") == "unavailable":
        return {
            "status": "unavailable",
            "block": block_id,
            "detail": str(result.get("error") or "not configured"),
        }
    if "error" in result and str(result.get("mode") or "").lower() in ("unconfigured", "offline"):
        return {
            "status": "unavailable",
            "block": block_id,
            "detail": str(result.get("error") or "not configured"),
        }
    return {"status": "success", "block": block_id, "result": result}


def interpret_exception(block_id: str, exc: BaseException) -> dict[str, Any]:
    detail = "%s: %s" % (type(exc).__name__, exc)
    if is_unavailable_text(detail):
        return {"status": "unavailable", "block": block_id, "detail": detail}
    return {"status": "error", "block": block_id, "detail": detail}


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))
