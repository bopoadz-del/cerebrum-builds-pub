"""Google Drive capability: report the integration's credential posture.

Distinct behaviour: this handler never turns an unconfigured account into a
failure. It asks the block for status and stores what an operator needs to act
on - whether credentials are configured, whether a token is live, and the
instructions the block returned - flagging ``missing_credential_settings``
when nothing is set up.
"""

from __future__ import annotations

from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "google_drive"
ENTITY = "google_drive"
BLOCK_IDS = ["google_drive"]
BLOCK_DEFAULT_ACTIONS = {"google_drive": "status"}

_BLOCK = BLOCK_IDS[0]


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    try:
        result = execute(_BLOCK, {"operation": "status"})
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    authenticated = bool(result.get("authenticated"))
    credentials_configured = bool(result.get("credentials_configured"))
    instructions = str(result.get("instructions") or "")
    auth_url = str(result.get("auth_url") or "")
    mode = str(result.get("mode") or "unconfigured")

    if credentials_configured:
        integration_status = "configured"
    else:
        # Missing credential settings is a reported state, not a refusal.
        integration_status = "missing_credential_settings"

    setup_hint = instructions or (
        "Set the Drive credential environment variables, then re-check status."
        if not credentials_configured
        else "Credentials are present; a status re-check confirms the token."
    )

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "folder_id": str(data.get("folder_id") or ""),
        "file_name": str(data.get("file_name") or ""),
        "mime_type": str(data.get("mime_type") or ""),
        "credentials_configured": credentials_configured,
        "authenticated": authenticated,
        "auth_mode": mode,
        "auth_url": auth_url,
        "integration_status": integration_status,
        "setup_hint": setup_hint,
    }
    return {"ok": True, "record": record}
