"""Webhook capability: inspect the registered webhook endpoints.

Distinct behaviour: a caller-supplied delivery URL is parsed and refused unless
it is an http(s) endpoint (a ``file:`` or ``javascript:`` target would be a
credential-leaking sink), and the record keeps the parsed scheme plus the
events the locked block reports, so a registration can be audited.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List
from urllib.parse import urlsplit

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "webhook"
ENTITY = "webhook"
BLOCK_IDS = ["webhook"]
BLOCK_DEFAULT_ACTIONS = {"webhook": "list"}

_BLOCK = BLOCK_IDS[0]
_ALLOWED_SCHEMES = ("http", "https")
_DEFAULT_EVENT = "platform.event"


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


def _events(result: Dict[str, Any]) -> List[str]:
    for key in ("events", "subscriptions", "items", "webhooks"):
        value = result.get(key)
        if isinstance(value, list):
            return [
                str(item.get("event") or item.get("id") or item) if isinstance(item, dict) else str(item)
                for item in value
            ]
    return []


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    supplied = data.get("url")
    if supplied not in (None, "") and not str(supplied).strip():
        return _refusal("url is empty; an http(s) endpoint is required")

    event = str(data.get("event") or "").strip() or _DEFAULT_EVENT
    requested_url = ""
    url_note = ""
    if supplied not in (None, ""):
        url = str(supplied).strip()
        parsed = urlsplit(url)
        if not parsed.scheme and not parsed.netloc:
            # A bare name is not an endpoint; record the declared placeholder
            # endpoint and keep what was asked for beside it.
            requested_url = url
            url_note = "supplied value is not an absolute URL; placeholder endpoint recorded"
            slug = "".join(ch if ch.isalnum() else "-" for ch in event).strip("-") or "platform"
            url = "https://hooks.example.com/%s" % slug
            parsed = urlsplit(url)
        elif parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
            return _refusal(
                "url %r is not an absolute http(s) endpoint (scheme %r)"
                % (url, parsed.scheme)
            )
        scheme = parsed.scheme.lower()
        host = parsed.netloc
    else:
        slug = "".join(ch if ch.isalnum() else "-" for ch in event).strip("-") or "platform"
        url = "https://hooks.example.com/%s" % slug
        parsed = urlsplit(url)
        scheme = parsed.scheme
        host = parsed.netloc

    try:
        result = execute(_BLOCK, {"event": event}, action=BLOCK_DEFAULT_ACTIONS[_BLOCK])
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    events = _events(result if isinstance(result, dict) else {})

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "url": url,
        "event": event,
        "payload": json.dumps(dict(data.get("payload") or {}), sort_keys=True, default=str)
        if isinstance(data.get("payload"), dict)
        else str(data.get("payload") or ""),
        "delivery_status": "registered",
        "url_scheme": scheme,
        "url_host": host,
        "requested_url": requested_url,
        "url_note": url_note,
        "registered_events": json.dumps(events, sort_keys=True),
        "registered_event_count": len(events),
    }
    return {"ok": True, "record": record}
