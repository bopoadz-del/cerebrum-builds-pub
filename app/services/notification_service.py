"""Stores each notice before sending; alerts default to the held e-mail address."""

from __future__ import annotations

from typing import Any, Iterable

from fastapi import BackgroundTasks

from .. import clock
from .. import db as dbmod
from ..adapters import notification as notif_adapter
from ..security import active_members, members_with_role
from . import audit_service

ALERT_KINDS = (
    "inspection_request_waiting",
    "inspection_request_refused",
    "temperature_out_of_limit",
    "cylinder_result_low",
    "non_conformance_raised",
    "non_conformance_waiting_closeout",
    "formwork_clearance_waiting",
    "admin_notice",
)


def _recipients_for_roles(db: Any, team_id: Any, roles: Iterable[str], actor_id: str | None,
                          include_actor: bool = False) -> list[dict[str, Any]]:
    people = active_members(db, team_id)
    wanted = set(roles)
    chosen = [p for p in people if p["role"] in wanted and (include_actor or p["user_id"] != actor_id)]
    if not chosen:
        chosen = [p for p in people if p["role"] == "administrator" and (include_actor or p["user_id"] != actor_id)]
    if not chosen:
        chosen = [p for p in people if (include_actor or p["user_id"] != actor_id)]
    if not chosen and actor_id:
        chosen = [p for p in people if p["user_id"] == actor_id]
    seen: set[str] = set()
    out = []
    for p in chosen:
        if p["user_id"] in seen or not p.get("email"):
            continue
        seen.add(p["user_id"])
        out.append(p)
    return out


def recipients_inspectors(db: Any, team_id: Any, actor_id: str | None) -> list[dict[str, Any]]:
    return _recipients_for_roles(db, team_id, ["inspector"], actor_id)


def recipients_refused(db: Any, team_id: Any, raiser_id: str) -> list[dict[str, Any]]:
    people = active_members(db, team_id)
    chosen = [p for p in people if p["user_id"] == raiser_id]
    return chosen or _recipients_for_roles(db, team_id, ["site_engineer"], raiser_id)


def recipients_temperature(db: Any, team_id: Any, actor_id: str | None) -> list[dict[str, Any]]:
    return _recipients_for_roles(db, team_id, ["site_engineer", "quality_engineer"], actor_id)


def recipients_quality(db: Any, team_id: Any, actor_id: str | None) -> list[dict[str, Any]]:
    return _recipients_for_roles(db, team_id, ["quality_engineer"], actor_id)


def recipients_quality_and_assigned(db: Any, team_id: Any, actor_id: str | None, assigned_id: str | None) -> list[dict[str, Any]]:
    people = active_members(db, team_id)
    by_id = {p["user_id"]: p for p in people}
    chosen: list[dict[str, Any]] = []
    for p in people:
        if p["role"] == "quality_engineer" and p["user_id"] != actor_id:
            chosen.append(p)
    if assigned_id and assigned_id in by_id:
        chosen.append(by_id[assigned_id])
    if not chosen:
        chosen = _recipients_for_roles(db, team_id, ["quality_engineer"], actor_id)
    seen: set[str] = set()
    out = []
    for p in chosen:
        if p["user_id"] in seen or not p.get("email"):
            continue
        seen.add(p["user_id"])
        out.append(p)
    return out


def recipients_supervisors(db: Any, team_id: Any, actor_id: str | None) -> list[dict[str, Any]]:
    return _recipients_for_roles(db, team_id, ["site_supervisor"], actor_id)


def recipients_team(db: Any, team_id: Any) -> list[dict[str, Any]]:
    return [p for p in active_members(db, team_id) if p.get("email")]


def queue_notice(db: Any, team_id: Any, kind: str, subject: str, message: str,
                 recipient: dict[str, Any], created_by: str | None = None) -> int:
    sc = dbmod.scoped(db, team_id)
    return sc.insert("notices", {
        "kind": kind,
        "subject": subject,
        "message": message,
        "recipient_id": recipient["user_id"],
        "recipient_name": recipient.get("name") or "",
        "recipient_email": recipient.get("email") or "",
        "state": "queued",
        "created_by": created_by,
        "created_at": clock.now_utc(),
    })


def _update_from_block_notice(db: Any, team_id: Any, row: dict[str, Any], block_notice: dict[str, Any]) -> dict[str, Any]:
    sc = dbmod.scoped(db, team_id)
    block_state = block_notice.get("state")
    deliveries = block_notice.get("deliveries") or {}
    email_delivery = deliveries.get("email") or (next(iter(deliveries.values())) if deliveries else {})
    delivery_state = (email_delivery or {}).get("state")
    why = (email_delivery or {}).get("why")
    updates: dict[str, Any] = {"notice_id": block_notice.get("notice_id")}
    if block_state == "sent" or delivery_state == "sent":
        updates.update(state="sent", error=None, sent_at=clock.now_utc())
    elif delivery_state in ("sending", "waiting"):
        updates.update(state="unsure" if delivery_state == "sending" else "failed",
                       error=why or ("it may be out and is not sent again" if delivery_state == "sending" else "waiting to be sent"))
    elif delivery_state == "failed" or block_state == "open":
        updates.update(state="failed", error=why or "the channel did not take the notice")
    elif block_state == "recorded":
        updates.update(state="failed", error="no channel is switched on for this kind of notice")
    else:
        updates.update(state="failed", error=why or "the channel did not take the notice")
    sc.update("notices", updates, {"id": row["id"]})
    return {**row, **updates}


def dispatch_notice(db: Any, team_id: Any, row_id: Any) -> dict[str, Any] | None:
    sc = dbmod.scoped(db, team_id)
    rows = sc.read("notices", {"id": row_id}, limit=1)
    if not rows:
        return None
    row = rows[0]
    if row.get("state") == "sent" or row.get("state") == "unsure":
        return row
    recipient = {"user_id": row["recipient_id"], "email": row["recipient_email"], "name": row.get("recipient_name")}
    # Default e-mail on for the held address the first time; never override a person's own choice.
    notif_adapter.ensure_default_email(team_id, row["recipient_id"], row["recipient_email"])
    result = notif_adapter.notify(team_id, row["recipient_id"], row["kind"],
                                  row.get("subject") or "CON101 site alert", row.get("message") or "")
    if result.get("status") == "error":
        sc.update("notices", {"state": "failed", "error": str(result.get("error") or "notification failed")}, {"id": row_id})
        return {**row, "state": "failed", "error": result.get("error")}
    notices = result.get("notices") or []
    if not notices:
        error = result.get("note") or "nobody switched this kind on, so no notice was sent"
        sc.update("notices", {"state": "failed", "error": error}, {"id": row_id})
        return {**row, "state": "failed", "error": error}
    updated = _update_from_block_notice(db, team_id, row, notices[0])
    return updated


def _background_dispatch(team_id: Any, row_id: Any) -> None:
    try:
        db = dbmod.ensure_initialized()
        dispatch_notice(db, team_id, row_id)
    except Exception:
        pass


def alert(db: Any, team_id: Any, kind: str, subject: str, message: str,
          recipients: list[dict[str, Any]], created_by: str | None,
          background_tasks: BackgroundTasks | None = None) -> list[int]:
    ids = []
    for recipient in recipients:
        if not recipient.get("email"):
            continue
        row_id = queue_notice(db, team_id, kind, subject, message, recipient, created_by)
        ids.append(int(row_id))
        audit_service.log_event(team_id, created_by or recipient["user_id"], f"notice.queue.{kind}",
                                resource_type="notice", resource_id=row_id,
                                details={"recipient": recipient["user_id"], "kind": kind})
        if background_tasks is not None:
            background_tasks.add_task(_background_dispatch, team_id, row_id)
        else:
            dispatch_notice(db, team_id, row_id)
    return ids


def _block_notice_outcome(block_notice: dict[str, Any]) -> tuple[str, str | None]:
    block_state = block_notice.get("state")
    deliveries = block_notice.get("deliveries") or {}
    email_delivery = deliveries.get("email") or (next(iter(deliveries.values())) if deliveries else {})
    delivery_state = (email_delivery or {}).get("state")
    why = (email_delivery or {}).get("why")
    if block_state == "sent" or delivery_state == "sent":
        return "sent", None
    if delivery_state == "sending":
        return "unsure", why or "it may be out and is not sent again"
    if delivery_state == "failed" or block_state == "open":
        return "failed", why or "the channel did not take the notice"
    return "failed", why or "no channel is switched on for this kind of notice"


def dispatch_team(db: Any, team_id: Any) -> dict[str, int]:
    """Retry open notices through the notification block's send_open; never resend an unsure one."""
    sc = dbmod.scoped(db, team_id)
    rows = sc.read("notices", order="-id")
    by_block_id = {r["notice_id"]: r for r in rows if r.get("notice_id")}
    touched_ids: set[int] = set()
    result = notif_adapter.send_open(team_id)
    if result.get("status") != "error":
        for block_notice in result.get("notices") or []:
            row = by_block_id.get(block_notice.get("notice_id"))
            if row is None:
                continue
            state, error = _block_notice_outcome(block_notice)
            updates: dict[str, Any] = {"state": state, "error": error}
            if state == "sent":
                updates["sent_at"] = clock.now_utc()
            sc.update("notices", updates, {"id": row["id"]})
            touched_ids.add(row["id"])
        for unsure in result.get("unsure") or []:
            row = by_block_id.get(unsure.get("notice_id"))
            if row is None:
                continue
            sc.update("notices", {"state": "unsure", "error": unsure.get("why") or "it may be out and is not sent again"}, {"id": row["id"]})
            touched_ids.add(row["id"])
    # Notices whose first attempt never produced a block notice are queued again.
    for row in sc.read("notices", {"state": {"in": ["queued", "failed"]}}):
        if not row.get("notice_id"):
            updated = dispatch_notice(db, team_id, row["id"])
            if updated:
                touched_ids.add(row["id"])
    counts = {"sent": 0, "failed": 0, "unsure": 0}
    for row_id in touched_ids:
        current = sc.read("notices", {"id": row_id}, limit=1)
        if not current:
            continue
        state = current[0].get("state")
        if state in counts:
            counts[state] += 1
    return counts
