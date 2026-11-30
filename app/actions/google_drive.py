"""Google Drive capability — lists Drive files for a contractor's documents.

READS: the query/folder and the Drive access token the operator configures.
WRITES: the Drive listing, or a declared-unavailable answer naming the
        setting the connector needs.
NEVER: pretends a listing came back when no credential is configured.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "google_drive"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["google_drive"]
BLOCK_DEFAULT_ACTIONS = {"google_drive": _DEFAULT_ACTIONS.get("google_drive")}

SETTING = "GOOGLE_ACCESS_TOKEN"
_AUTH_MARKERS = ("not authenticated", "access token", "unable to list", "auth")


def _is_missing_credential(message: str) -> bool:
    text = (message or "").lower()
    return any(marker in text for marker in _AUTH_MARKERS)


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "folder_id": data.get("folder_id"),
        "query": data.get("query"),
        "access_token": data.get("access_token"),
    }

    ok, auth_state = block_call("google_drive", {}, action="auth")
    if not ok:
        return refusal("google drive auth check failed: " + block_error(auth_state), block="google_drive")
    if not auth_state.get("authenticated"):
        record["connection_status"] = "unavailable"
        return {
            "ok": True,
            "record": record,
            "blocks_unavailable": ["google_drive"],
            "settings": [SETTING],
            "error_kind": "unavailable",
            "result": {
                "connection_status": "unavailable",
                "authenticated": False,
                "auth_url": auth_state.get("auth_url"),
                "detail": "Google Drive needs %s before it can list files" % SETTING,
            },
        }

    ok, listing = block_call(
        "google_drive",
        {
            "query": data.get("query") or "",
            "folder_id": data.get("folder_id") or "",
            "limit": 100,
        },
        action="list",
        params={
            "query": data.get("query") or "",
            "folder_id": data.get("folder_id") or "",
            "access_token": data.get("access_token") or "",
        },
    )
    if not ok:
        message = block_error(listing)
        if _is_missing_credential(message):
            record["connection_status"] = "unavailable"
            return {
                "ok": True,
                "record": record,
                "blocks_unavailable": ["google_drive"],
                "settings": [SETTING],
                "error_kind": "unavailable",
                "result": {"connection_status": "unavailable", "detail": message},
            }
        return refusal("google drive refused the listing: " + message, block="google_drive")

    record["connection_status"] = "connected"
    return success(record, result={"files": listing.get("files") or [], "total": listing.get("total")})
