"""Durable outbox worker: store first, send outside the request, retry without duplicate send, show unsure."""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

from factory_stamped.store_blocks import run

from .clock import now_utc
from .config import get_settings
from .store import store

log = logging.getLogger(__name__)
_task: Optional[asyncio.Task] = None
_wakeup = threading.Event()


def wake() -> None:
    _wakeup.set()


def _tenant(row: dict[str, Any]) -> str:
    return row.get("customer_id") or "preboarding"


def _allow_local_webhook() -> None:
    s = get_settings()
    if s.notify_webhook_url and not os.getenv("NOTIFY_WEBHOOK_ALLOW_PRIVATE"):
        host = (urlparse(s.notify_webhook_url).hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1") or host.startswith("10.") or host.startswith("192.168."):
            os.environ["NOTIFY_WEBHOOK_ALLOW_PRIVATE"] = "1"


def _find_block_notice(tenant: str, person_id: str, block_notice_id: str) -> Optional[dict[str, Any]]:
    try:
        res = run("notification", action="notices",
                  input={"action": "notices", "tenant_id": tenant, "person_id": person_id, "limit": 200})
        for n in res.get("notices") or []:
            if n.get("notice_id") == block_notice_id:
                return n
    except Exception:
        return None
    return None


def _delivery_states(block_notice: dict[str, Any]) -> list[str]:
    return [str(v.get("state")) for v in (block_notice.get("deliveries") or {}).values()]


def _classify(block_notice: dict[str, Any]) -> tuple[str, Optional[str]]:
    states = _delivery_states(block_notice)
    if any(s == "sending" for s in states):
        return "unsure", "the message may be out; it is not sent again until settled"
    if states and all(s == "sent" for s in states):
        return "sent", None
    if any(s == "failed" for s in states):
        reasons = [str(v.get("why") or "failed") for v in (block_notice.get("deliveries") or {}).values()
                   if v.get("state") == "failed"]
        return "failed", reasons[0] if reasons else "the channel did not take it"
    if not states:
        return "outbox", "no channel is switched on for this notice"
    return "pending", None


def deliver_one(row: dict[str, Any]) -> tuple[str, Optional[str]]:
    """Try one notice. Returns (new_delivery_state, error). Never sends a notice whose delivery state is sending."""
    st = store()
    tenant = _tenant(row)
    channel, address_kind = _channel_for(row)
    if not channel:
        return "outbox", "no notification provider is configured"
    person_id = row["recipient_user_id"]
    block_id = row.get("block_notice_id")
    # If a block notice was already raised for this row, inspect its true state before any retry.
    if block_id:
        existing = _find_block_notice(tenant, person_id, block_id)
        if existing is not None:
            state, why = _classify(existing)
            if state == "sent":
                return "sent", None
            if state == "unsure":
                return "unsure", why
            if state == "outbox":
                return "outbox", why
            # open/failed: send_open retries waiting or failed only, never sending or sent.
            try:
                res = run("notification", action="send_open",
                          input={"action": "send_open", "tenant_id": tenant, "person_id": person_id, "notice_id": block_id})
                notices = {n.get("notice_id"): n for n in res.get("notices") or []}
                after = notices.get(block_id) or _find_block_notice(tenant, person_id, block_id)
                if after is not None:
                    return _classify(after)
                return "pending", "the notice was not attempted"
            except Exception as exc:
                return "failed", f"{type(exc).__name__}: {exc}"
        # The block notice is gone; fall through and raise a new one (the old never reached a channel).
    if channel == "email" and get_settings().email_provider:
        # The email block owns EMAIL_PROVIDER=sendgrid|ses|smtp settings.
        from .notifications import send_email_with_email_block
        try:
            outcome = send_email_with_email_block(row)
        except Exception as exc:
            outcome = {"sent": False, "error": f"{type(exc).__name__}: {exc}"}
        if outcome.get("sent"):
            return "sent", None
        if "did not take" in str(outcome.get("error") or "").lower() and "may" in str(outcome.get("error") or "").lower():
            return "unsure", str(outcome.get("error"))
        return "failed", str(outcome.get("error") or "email provider failed")
    if channel == "webhook":
        _allow_local_webhook()
    body: dict[str, Any] = {
        "action": "notify", "tenant_id": tenant, "person_id": person_id,
        "kind": row.get("kind") or "system", "subject": row.get("subject") or "",
        "message": row.get("message") or "", "channels": [channel],
        "payload": {"product_notice_id": row["id"], "notice_kind": row.get("kind")},
    }
    if address_kind == "email" and row.get("recipient_email"):
        body["to"] = row["recipient_email"]
    try:
        res = run("notification", action="notify", input=body)
    except Exception as exc:
        return "failed", f"{type(exc).__name__}: {exc}"
    notices = res.get("notices") or []
    if not notices:
        note = res.get("note") or res.get("error") or "no notice was raised"
        return "failed", str(note)
    shown = notices[0]
    state, why = _classify(shown)
    st.update("notices", {"block_notice_id": shown.get("notice_id")}, {"id": row["id"]})
    return state, why


def _channel_for(row: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    from .notifications import configured_channel
    ch, address_kind = configured_channel()
    return row.get("channel") or ch, address_kind


def process_notices(ids: Optional[list[str]] = None, limit: int = 100) -> dict[str, Any]:
    """Deliver pending/failed notices. Unsure notices are shown, never sent again."""
    st = store()
    rows: list[dict[str, Any]] = []
    if ids:
        for nid in ids:
            r = st.get("notices", nid)
            if r:
                rows.append(r)
    else:
        seen = set()
        for status in ("pending", "failed"):
            try:
                for r in st.read("notices", {"status": status}, order="created_at", limit=limit):
                    if r["id"] not in seen:
                        seen.add(r["id"])
                        rows.append(r)
            except Exception:
                continue
    attempted = sent = failed = unsure = 0
    for row in rows:
        if row.get("status") in ("sent", "unsure"):
            if row.get("status") == "unsure":
                unsure += 1
            continue
        state, why = deliver_one(row)
        attempted += 1
        patch: dict[str, Any] = {"delivery_state": state, "last_error": why,
                                 "attempts": int(row.get("attempts") or 0) + 1}
        if state == "sent":
            patch.update({"status": "sent", "sent_at": now_utc().isoformat()})
            sent += 1
        elif state == "failed":
            patch.update({"status": "failed"})
            failed += 1
        elif state == "unsure":
            patch.update({"status": "unsure"})
            unsure += 1
        elif state == "outbox":
            patch.update({"status": "stored"})
        else:
            patch.update({"status": "pending"})
        try:
            st.update("notices", patch, {"id": row["id"]})
        except Exception:
            log.warning("could not update notice state for %s", row.get("id"))
    return {"attempted_count": attempted, "sent_count": sent, "failed_count": failed, "unsure_count": unsure,
            "checked_at": now_utc().isoformat()}


async def _loop() -> None:
    while True:
        try:
            await asyncio.to_thread(process_notices)
        except Exception as exc:
            log.warning("notification dispatcher pass failed: %s", type(exc).__name__)
        await asyncio.sleep(0.25)


def start() -> Optional[asyncio.Task]:
    global _task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    if _task is None or _task.done():
        _task = loop.create_task(_loop())
    return _task


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except (asyncio.CancelledError, Exception):
            pass
        _task = None
