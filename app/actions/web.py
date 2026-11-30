"""Web capability — fetch or parse a page through the web block.

READS: the URL, the operation and the provider mode.
WRITES: the fetched content / extracted links.
NEVER: presents mock content as a live fetch — the mode is recorded.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "web"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["web"]
BLOCK_DEFAULT_ACTIONS = {"web": _DEFAULT_ACTIONS.get("web")}

OPERATIONS = ("extract_links", "extract_text", "fetch")
PROVIDERS = ("mock", "live")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    url = str(data.get("url") or "").strip()
    if not url:
        return refusal("url is required", field="url", reason="missing_required")
    operation = str(data.get("operation") or "fetch").strip().lower()
    provider = str(data.get("provider") or "mock").strip().lower()
    if operation not in OPERATIONS:
        return refusal("operation is not declared", field="operation", allowed=list(OPERATIONS))
    if provider not in PROVIDERS:
        return refusal("provider is not declared", field="provider", allowed=list(PROVIDERS))
    if provider == "live" and not url.startswith(("http://", "https://")):
        return refusal("a live fetch needs an http(s) url", field="url")

    ok, result = block_call(
        "web",
        {"url": url},
        action=operation,
        params={"provider": provider, "url": url},
    )
    if not ok:
        return refusal("web block refused the request: " + block_error(result), block="web")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "url": url,
        "operation": operation,
        "provider": provider,
    }
    return success(
        record,
        result={
            "provider": result.get("provider") or provider,
            "content": result.get("content"),
            "links": result.get("links"),
            "title": result.get("title"),
        },
    )
