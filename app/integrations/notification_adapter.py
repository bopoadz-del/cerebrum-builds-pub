"""Adapter over the pulled notification block: store first, send over the deploy channel, never double-send."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from factory_stamped.store_blocks import run

from app.config import settings
from app.config import policy
from app.core.errors import conflict, unavailable
from app.db import repo
from app.integrations import database_adapter, email_adapter, user_auth_adapter


def _sync_environment() -> None:
    """The block reads SMTP_URL and NOTIFY_SMTP_FROM per delivery; keep them current from lazy settings."""
    try:
        url = settings.smtp_url()
    except Exception:  # noqa: BLE001 - a malformed SMTP_PORT leaves no URL, which the block reports
        url = ""
    os.environ["SMTP_URL"] = url
    os.environ["NOTIFY_SMTP_FROM"] = settings.default_from_email()


def _call(payload: dict[str, Any]) -> dict[str, Any]:
    _sync_environment()
    try:
        result = run("notification", input=payload)
    except RuntimeError as exc:
        raise unavailable(f"The notification block refused the call: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise unavailable(f"The notification block could not be reached: {exc}") from exc
    if not isinstance(result, dict):
        raise unavailable("The notification block gave no answer")
    if result.get("status") == "error" and payload.get("action") not in ("notices",):
        raise unavailable(str(result.get("error") or "The notification block refused the call"))
    return result


def _channel() -> str:
    try:
        return settings.notify_channel()
    except ValueError as exc:
        raise unavailable(str(exc)) from exc


def _provider_selected() -> str | None:
    """EMAIL_PROVIDER selects the pulled email block as the mail sender; an invalid value is refused loudly."""
    try:
        return email_adapter.provider_selected()
    except ValueError as exc:
        raise unavailable(str(exc)) from exc


def _receipts(customer_id: str, notice_id: str) -> list[dict[str, Any]]:
    if not notice_id:
        return []
    try:
        return repo.history_for(customer_id, "notice", notice_id)
    except Exception:  # noqa: BLE001 - a missing receipt is read as not yet delivered
        return []


def _record_receipt(customer_id: str, notice_id: str, person_id: str, state: str, why: str) -> None:
    """Keep the email-block transport outcome beside the notice the notification block stored."""
    def work(t: Any) -> None:
        repo.insert_history(
            t,
            customer_id,
            "notice",
            notice_id,
            "notice_delivery",
            "state",
            "",
            state,
            why,
            person_id,
        )

    repo.ensure_ready()
    database_adapter.run_and_retry(work, customer_id)


def latest_receipt(customer_id: str, notice_id: str) -> dict[str, Any] | None:
    rows = _receipts(customer_id, notice_id)
    return rows[-1] if rows else None


def _store_notice_without_block_delivery(
    customer_id: str,
    person_id: str,
    kind: str,
    message: str,
    subject: str,
    channel: str,
) -> dict[str, Any]:
    """Store the notice in the notification block first, with the deploy channel paused while it is stored."""
    switched_off = False
    try:
        _call(
            {
                "action": "set_preferences",
                "tenant_id": customer_id,
                "person_id": person_id,
                "preferences": {channel: {"*": False}},
            }
        )
        switched_off = True
    except Exception:  # noqa: BLE001 - if it cannot be switched off, the block store still records the notice
        switched_off = False
    try:
        return _call(
            {
                "action": "notify",
                "tenant_id": customer_id,
                "person_id": person_id,
                "kind": kind,
                "message": message,
                "subject": subject,
            }
        )
    finally:
        if switched_off:
            try:
                _call(
                    {
                        "action": "set_preferences",
                        "tenant_id": customer_id,
                        "person_id": person_id,
                        "preferences": {channel: {"*": True}},
                    }
                )
            except Exception:  # noqa: BLE001 - the notice is already stored
                pass


def preferences(customer_id: str, person_id: str) -> dict[str, Any]:
    result = _call(
        {
            "action": "preferences",
            "tenant_id": customer_id,
            "person_id": person_id,
        }
    )
    return result


def channel_enabled_for_kind(customer_id: str, person_id: str, channel: str, kind: str) -> bool:
    try:
        prefs = preferences(customer_id, person_id)
    except Exception:  # noqa: BLE001 - no stored preference means no channel switched on
        return False
    chosen = (prefs.get("preferences") or {}).get(channel) or {}
    value = chosen.get(kind, chosen.get("*"))
    return value is True


def set_preferences(customer_id: str, person_id: str, channel: str, enabled: bool) -> dict[str, Any]:
    if channel not in policy.NOTIFICATION_CHANNELS:
        raise conflict(f"channel must be one of {', '.join(policy.NOTIFICATION_CHANNELS)}", field="channel")
    result = _call(
        {
            "action": "set_preferences",
            "tenant_id": customer_id,
            "person_id": person_id,
            "preferences": {channel: {"*": bool(enabled)}},
        }
    )
    return {
        "channel": channel,
        "enabled": bool(enabled),
        "preferences": result.get("preferences") or {},
        "addresses": result.get("addresses") or {},
    }


def enable_stored_channel(customer_id: str, person_id: str, email: str) -> dict[str, Any]:
    """At user creation: switch the deploy channel on for every notice kind and store the person's own e-mail."""
    channel = _channel()
    payload: dict[str, Any] = {
        "action": "set_preferences",
        "tenant_id": customer_id,
        "person_id": person_id,
        "preferences": {channel: {"*": True}},
    }
    if channel in ("smtp", "email"):
        payload["addresses"] = {channel: email}
    result = _call(payload)
    return {"channel": channel, "preferences": result.get("preferences") or {}, "addresses": result.get("addresses") or {}}


def _find_new_notice(customer_id: str, person_id: str, kind: str, message: str) -> dict[str, Any] | None:
    try:
        result = _call(
            {
                "action": "notices",
                "tenant_id": customer_id,
                "person_id": person_id,
                "limit": 20,
            }
        )
    except Exception:  # noqa: BLE001
        return None
    for notice in result.get("notices") or []:
        if notice.get("kind") == kind and notice.get("message") == message:
            return notice
    return None


def raise_notice(
    customer_id: str,
    person_id: str,
    kind: str,
    message: str,
    subject: str,
    *,
    to_email: str | None = None,
    wait_seconds: float = 0.4,
) -> dict[str, Any]:
    """Store the notice before any provider is called; return at once, while a slow provider delays only its own message."""
    channel = _channel()
    provider = _provider_selected()
    enabled = channel_enabled_for_kind(customer_id, person_id, channel, kind)
    box: dict[str, Any] = {}

    if provider and channel in ("smtp", "email") and enabled and to_email:
        def provider_worker() -> None:
            try:
                stored = _store_notice_without_block_delivery(
                    customer_id, person_id, kind, message, subject, channel
                )
                notices = stored.get("notices") or []
                notice = notices[0] if notices else {}
                notice_id = notice.get("notice_id")
                state = "failed"
                why = ""
                try:
                    sent = email_adapter.send_email(to_email, subject, message)
                    if sent.get("sent"):
                        state = "sent"
                    else:
                        why = str(sent.get("error") or "the email provider did not take the message")
                except Exception as exc:  # noqa: BLE001
                    why = str(exc)
                if notice_id:
                    _record_receipt(customer_id, notice_id, person_id, state, why)
                box["result"] = {
                    "notice_id": notice_id,
                    "recipient_id": person_id,
                    "status": state,
                    "channel": channel,
                    "notice": notice,
                    "error": why or None,
                }
            except Exception as exc:  # noqa: BLE001
                box["error"] = str(exc)

        _sync_environment()
        thread = threading.Thread(target=provider_worker, name=f"notice-{kind}", daemon=True)
        thread.start()
        thread.join(timeout=max(0.0, wait_seconds))
        if not thread.is_alive() and "result" in box:
            return box["result"]
        if not thread.is_alive() and "error" in box:
            return {
                "notice_id": None,
                "recipient_id": person_id,
                "status": "failed",
                "channel": channel,
                "notice": {},
                "error": box.get("error"),
            }
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            notice = _find_new_notice(customer_id, person_id, kind, message)
            if notice is not None:
                return {
                    "notice_id": notice.get("notice_id"),
                    "recipient_id": person_id,
                    "status": notice.get("state") or "open",
                    "channel": channel,
                    "notice": notice,
                    "error": None,
                }
            time.sleep(0.03)
        return {
            "notice_id": None,
            "recipient_id": person_id,
            "status": "open",
            "channel": channel,
            "notice": {},
            "error": None,
        }

    payload: dict[str, Any] = {
        "action": "notify",
        "tenant_id": customer_id,
        "person_id": person_id,
        "kind": kind,
        "message": message,
        "subject": subject,
    }
    if enabled:
        payload["channels"] = [channel]
        if channel in ("smtp", "email") and to_email:
            payload["to"] = to_email
    # When the person switched the channel off, channels stays absent: the block records the notice with no delivery.

    def worker() -> None:
        try:
            box["result"] = _call(payload)
        except Exception as exc:  # noqa: BLE001
            box["error"] = str(exc)

    _sync_environment()
    thread = threading.Thread(target=worker, name=f"notice-{kind}", daemon=True)
    thread.start()
    thread.join(timeout=max(0.0, wait_seconds))

    if not thread.is_alive() and "result" in box:
        result = box["result"]
        notices = result.get("notices") or []
        notice = notices[0] if notices else {}
        return {
            "notice_id": notice.get("notice_id"),
            "recipient_id": person_id,
            "status": notice.get("state") or ("sent" if result.get("sent") else "stored"),
            "channel": channel,
            "notice": notice,
            "error": None,
        }
    if not thread.is_alive() and "error" in box:
        return {
            "notice_id": None,
            "recipient_id": person_id,
            "status": "failed",
            "channel": channel,
            "notice": {},
            "error": box.get("error"),
        }

    # The provider is slow; the notice was stored before the provider call. Find it without waiting for the network.
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        notice = _find_new_notice(customer_id, person_id, kind, message)
        if notice is not None:
            return {
                "notice_id": notice.get("notice_id"),
                "recipient_id": person_id,
                "status": notice.get("state") or "open",
                "channel": channel,
                "notice": notice,
                "error": None,
            }
        time.sleep(0.03)
    return {
        "notice_id": None,
        "recipient_id": person_id,
        "status": "open",
        "channel": channel,
        "notice": {},
        "error": None,
    }


def list_notices(customer_id: str, person_id: str, limit: int = 200) -> dict[str, Any]:
    result = _call(
        {
            "action": "notices",
            "tenant_id": customer_id,
            "person_id": person_id,
            "limit": limit,
        }
    )
    return result


def list_all_notices(customer_id: str, limit: int = 500) -> dict[str, Any]:
    result = _call(
        {
            "action": "notices",
            "tenant_id": customer_id,
            "everyone": True,
            "limit": limit,
        }
    )
    return result


def send_open(customer_id: str) -> dict[str, Any]:
    _sync_environment()
    channel = _channel()
    provider = _provider_selected()
    result = _call({"action": "send_open", "tenant_id": customer_id})
    notices = result.get("notices") or []
    sent = 0
    failed = 0
    for notice in notices:
        deliveries = notice.get("deliveries") or {}
        if notice.get("state") == "sent":
            sent += 1
        if any(isinstance(d, dict) and d.get("state") == "failed" for d in deliveries.values()):
            failed += 1
    open_count = int(result.get("still_open") or 0)
    if "still_open" not in result:
        try:
            listing = list_all_notices(customer_id)
            open_count = sum(1 for n in listing.get("notices") or [] if n.get("state") == "open")
        except Exception:  # noqa: BLE001
            open_count = 0

    if provider and channel in ("smtp", "email"):
        try:
            all_notices = list_all_notices(customer_id).get("notices") or []
        except Exception:  # noqa: BLE001
            all_notices = []
        for notice in all_notices:
            if notice.get("state") != "recorded":
                continue
            notice_id = notice.get("notice_id")
            receipts = _receipts(customer_id, notice_id)
            if not receipts or receipts[-1].get("new_value") != "failed":
                continue
            person_id = notice.get("person_id") or ""
            person = user_auth_adapter.person_by_id(person_id)
            email = (person or {}).get("email")
            if not email:
                continue
            try:
                retried = email_adapter.send_email(
                    email,
                    notice.get("subject") or "CON101 notice",
                    notice.get("message") or "",
                )
                if retried.get("sent"):
                    _record_receipt(customer_id, notice_id, person_id, "sent", "")
                    sent += 1
                else:
                    why = str(retried.get("error") or "the email provider did not take the message")
                    _record_receipt(customer_id, notice_id, person_id, "failed", why)
                    failed += 1
            except Exception as exc:  # noqa: BLE001
                _record_receipt(customer_id, notice_id, person_id, "failed", str(exc))
                failed += 1
        for notice in all_notices:
            if notice.get("state") != "recorded":
                continue
            receipts = _receipts(customer_id, notice.get("notice_id") or "")
            if receipts and receipts[-1].get("new_value") == "failed":
                open_count += 1
    return {"sent": sent, "failed": failed, "open": open_count, "raw": result}
