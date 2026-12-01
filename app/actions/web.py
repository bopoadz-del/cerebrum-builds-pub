"""web — fetch a public page through the Store web block.

The platform is offline unless the operator turns egress on. Offline the
answer says so (``fetched: false``) and reports what it resolved from the URL
— scheme, host, path and the content address of the request — instead of
passing the block's deterministic mock body off as a page it fetched.
"""

from __future__ import annotations

import os
from typing import Any, Dict
from urllib.parse import urlsplit

from app.actions._support import accept, digest, refuse, requested, request_digest
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "web"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["web"]

OPERATIONS = ("fetch", "extract_text", "extract_links")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    url = str(payload.get("url") or "https://example.com/")
    operation = str(payload.get("operation") or "fetch")
    if operation not in OPERATIONS:
        operation = "fetch"
    egress = os.getenv("PLATFORM_ALLOW_EGRESS") == "true"
    provider = "fetch" if egress else "mock"

    answer = execute("web", {"url": url},
                     params={"operation": operation, "provider": provider})
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="web")

    parts = urlsplit(url if "://" in url else f"//{url}", scheme="")
    content = answer.get("content") or ""
    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "url": url,
        "operation": answer.get("operation", operation),
        "provider": answer.get("provider", provider),
        "fetched": bool(egress),
        "reason": None if egress else "egress disabled (PLATFORM_ALLOW_EGRESS != true)",
        "endpoint": {
            "scheme": parts.scheme or None,
            "host": parts.hostname,
            "path": parts.path or "/",
            "query": parts.query or None,
        },
        "url_digest": digest(url),
        "content": content,
        "content_digest": digest(content),
        "content_bytes": len(content.encode("utf-8")),
    })
    if operation == "extract_links":
        result["links"] = sorted({
            token.strip("()<>,.;\"'") for token in content.split()
            if token.startswith("http://") or token.startswith("https://")
        })
    return accept(CAPABILITY_ID, result)
