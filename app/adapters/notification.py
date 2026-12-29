"""The notification block: per-person notices, preferences, open retries and settle."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run


def _call(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = run("notification", input=payload)
    except Exception as exc:  # block refusal or runtime error
        return {"status": "error", "error": str(exc)}
    if not isinstance(result, dict):
        return {"status": "error", "error": "the notification block did not answer"}
    return result


def notify(team_id: Any, person_id: str, kind: str, subject: str, message: str) -> dict[str, Any]:
    return _call({
        "action": "notify",
        "tenant_id": str(team_id),
        "person_id": person_id,
        "kind": kind,
        "subject": subject,
        "message": message,
    })


def notices(team_id: Any, person_id: str) -> dict[str, Any]:
    return _call({
        "action": "notices",
        "tenant_id": str(team_id),
        "person_id": person_id,
        "limit": 200,
    })


def preferences(team_id: Any, person_id: str) -> dict[str, Any]:
    return _call({
        "action": "preferences",
        "tenant_id": str(team_id),
        "person_id": person_id,
    })


def set_preferences(team_id: Any, person_id: str, preferences: dict[str, Any] | None = None,
                    addresses: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "set_preferences",
        "tenant_id": str(team_id),
        "person_id": person_id,
    }
    if preferences is not None:
        payload["preferences"] = preferences
    if addresses is not None:
        payload["addresses"] = addresses
    return _call(payload)


def mark_read(team_id: Any, person_id: str, notice_ids: list[str] | None = None, all_read: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "mark_read",
        "tenant_id": str(team_id),
        "person_id": person_id,
    }
    if all_read:
        payload["all"] = True
    else:
        payload["notice_ids"] = notice_ids or []
    return _call(payload)


def send_open(team_id: Any) -> dict[str, Any]:
    return _call({"action": "send_open", "tenant_id": str(team_id)})


def settle(team_id: Any, notice_id: str, channel: str, was_sent: bool) -> dict[str, Any]:
    return _call({
        "action": "settle",
        "tenant_id": str(team_id),
        "notice_id": notice_id,
        "channel": channel,
        "was_sent": bool(was_sent),
    })


def ensure_default_email(team_id: Any, person_id: str, email: str) -> dict[str, Any]:
    """Default e-mail alerts on for a held address the first time; never overrides a person's own choice."""
    current = preferences(team_id, person_id)
    if current.get("status") == "error":
        return current
    prefs = current.get("preferences") or {}
    addresses = current.get("addresses") or {}
    want_prefs = None
    want_addr = None
    if "email" not in prefs:
        want_prefs = {"email": {"*": True}}
    if addresses.get("email") != email:
        want_addr = {"email": email}
    if want_prefs is None and want_addr is None:
        return current
    return set_preferences(team_id, person_id, preferences=want_prefs, addresses=want_addr)
