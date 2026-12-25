"""Daemon worker: delivers open notices through the notification block and raises due-maintenance notices.

Started once per process. Every tick it:
  * lists each tenant's open notices and hands each one to notifications.deliver_notice,
    which sets the held address for the send_open call and clears it straight after, so a
    failed send is tried again and a notice already sent (or one marked unsure, "sending")
    is never sent twice;
  * raises a once-per-due maintenance notice to the owner for each schedule that is due
    or overdue (keyed by the next due date / next due hour meter, so the same due cycle
    is announced once).
A slow or refusing provider delays only its own notice: each send is bounded by the
notification block's own timeouts and the loop continues.
"""

from __future__ import annotations

import logging
import threading

from . import db, notifications

logger = logging.getLogger("fleet101.notifications")

_START_LOCK = threading.Lock()
_STATE: dict[str, object] = {"started": False, "thread": None, "wake": threading.Event()}


def kick() -> None:
    wake = _STATE.get("wake")
    if isinstance(wake, threading.Event):
        wake.set()


def start_worker() -> None:
    with _START_LOCK:
        if _STATE["started"]:
            return
        thread = threading.Thread(target=_loop, name="fleet101-notification-worker", daemon=True)
        _STATE["thread"] = thread
        _STATE["started"] = True
        thread.start()


def _loop() -> None:
    wake: threading.Event = _STATE["wake"]  # type: ignore[assignment]
    while True:
        try:
            process_once()
        except Exception:  # the worker must survive a bad tick
            logger.exception("notification worker tick failed")
        wake.wait(1.0)
        wake.clear()


def process_once() -> None:
    try:
        tenants = db.tenant_ids()
    except Exception:
        return
    for tenant in tenants:
        try:
            _deliver_open(tenant)
        except Exception:
            logger.exception("delivering notices for a tenant failed")
        try:
            _raise_due_maintenance(tenant)
        except Exception:
            logger.exception("maintenance notice check failed")


def _deliver_open(tenant: str) -> None:
    for notice in notifications.list_open_for_tenant(tenant):
        deliveries = notice.get("deliveries") or {}
        retry = any(d.get("state") in ("waiting", "failed") for d in deliveries.values())
        if retry:
            notifications.deliver_notice(tenant, notice)


def _raise_due_maintenance(tenant: str) -> None:
    from . import maintenance  # local import: maintenance does not import the worker
    from .timeutil import now_iso, today

    tdb = db.tenant_db(tenant)
    owner = tdb.read("customer_contacts", {"role": "owner"}, limit=1)
    if not owner:
        return
    owner_id = owner[0]["user_id"]
    if not notifications.held_email(tenant, owner_id):
        return
    as_of = today()
    schedules = [s for s in tdb.read("maintenance_schedules") if not s.get("ended")]
    machines = {m["id"]: m for m in tdb.read("machines")}
    for schedule in schedules:
        machine = machines.get(schedule["machine_id"])
        if not machine or machine.get("deleted"):
            continue
        due = maintenance.compute_due(machine, schedule, as_of)
        if due["status"] not in ("due", "overdue"):
            continue
        signature = f"{due.get('next_due_date') or ''}|{due.get('next_due_hour_meter') if due.get('next_due_hour_meter') is not None else ''}"
        if schedule.get("last_notice_key") == signature:
            continue
        subject = f"Machine {machine['fleet_ref']} is {due['status']} for service"
        parts = [f"Machine {machine['fleet_ref']} ({machine['machine_class']}) is {due['status']} for service."]
        if due.get("next_due_date"):
            parts.append(f"Next service due date: {due['next_due_date']}.")
        if due.get("next_due_hour_meter") is not None:
            parts.append(f"Next service due at hour meter: {due['next_due_hour_meter']} (machine reads {due.get('current_hour_meter')}).")
        notice_id = notifications.raise_notice(tenant, owner_id, "maintenance_due", subject, " ".join(parts))
        if notice_id:
            tdb.update_id("maintenance_schedules", schedule["id"], {"last_notice_key": signature, "updated_at": now_iso()})
            from .audit_adapter import log as audit_log

            audit_log(tenant, owner_id, "maintenance.notice_raised", resource_type="maintenance_schedule",
                      resource_id=schedule["id"], details={"machine_id": machine["id"], "status": due["status"]})
