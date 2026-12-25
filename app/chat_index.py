"""Adapter over vector_search: one collection per viewer inside the tenant, rebuilt when stale.

The collection is keyed "tenant_id:user_id". The owner's collection covers all the tenant's
records; a renter's collection covers only that renter's own contracts, bookings, invoices,
disputes, and the machines and current locations on their own contracts, so a question can
never reach another renter's data. Every write route bumps a per-viewer version in
chat_index_state; before answering, a viewer's collection is rebuilt from a viewer-scoped
query when stale. Each passage carries tenant_id, viewer_key, record_type, record_id and the
record's reference (fleet_ref, contract_number, invoice_number or booking id) for citation,
and never carries the other side's e-mail, phone or address.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from . import auth, db, scope, validation
from factory_stamped import store_blocks
from .errors import unavailable
from .money import money_str
from .payments import invoice_balance_summary
from .scope import Viewer
from .timeutil import now_iso, today

router = APIRouter()

MIN_SCORE = 0.12


def collection_name(tenant_id: str, user_id: str) -> str:
    return f"{tenant_id}:{user_id}"


def _vector_block(operation: str, collection: str, payload: dict[str, Any], **extra: Any) -> dict[str, Any]:
    try:
        out = store_blocks.run(
            "vector_search", operation=operation, collection=collection, input=payload, **extra,
        )
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    return out if isinstance(out, dict) else {"status": "error", "error": "the search block gave no answer"}


def _passage(viewer: Viewer, record_type: str, record_id: Any, reference: str, text: str) -> dict[str, Any]:
    return {
        "id": f"{record_type}:{record_id}",
        "text": text,
        "metadata": {
            "tenant_id": viewer.tenant_id, "viewer_key": viewer.user_id,
            "record_type": record_type, "record_id": str(record_id), "reference": reference,
        },
    }


def _machine_text(machine: dict[str, Any], location: dict[str, Any] | None) -> str:
    size = f", {float(machine['size_tonnes']):g} tonnes" if machine.get("size_tonnes") is not None else ""
    text = (f"Machine {machine['fleet_ref']} ({machine['machine_class']}{size}) is {machine['status']}; "
            f"hour meter {float(machine['hour_meter']):g}; home yard {machine['home_yard']}.")
    if location:
        text += f" Current location: {location['location_type']} at {location['site_name']} since {location['recorded_at']}."
    return text


def build_passages(tdb: db.TenantDB, viewer: Viewer) -> list[dict[str, Any]]:
    passages: list[dict[str, Any]] = []
    from . import money
    currency = money.currency()
    all_machines = {m["id"]: m for m in tdb.read("machines", {"deleted": False})}
    locations = {}
    for loc in tdb.read("locations", order="id"):
        locations[int(loc["machine_id"])] = loc  # latest by id wins
    contacts = {c["user_id"]: c for c in tdb.read("customer_contacts")}

    def party_name(user_id: str) -> str:
        c = contacts.get(user_id) or {}
        return c.get("company_name") or c.get("name") or ""

    if viewer.is_owner:
        machine_ids = set(all_machines)
        contract_filter = None
        booking_filter = None
        invoice_filter = None
        include_rates = True
        include_schedules = True
        include_locations = set(all_machines)
    else:
        contracts_own = tdb.read("contracts", {"renter_id": viewer.user_id}, order="id")
        machine_ids = {int(c["machine_id"]) for c in contracts_own}
        contract_filter = {"renter_id": viewer.user_id}
        booking_filter = {"renter_id": viewer.user_id}
        invoice_filter = {"renter_id": viewer.user_id}
        include_rates = False
        include_schedules = False
        open_contracts = [c for c in contracts_own if c["status"] == "accepted"]
        include_locations = {int(c["machine_id"]) for c in open_contracts}

    # machines
    for machine_id in sorted(machine_ids):
        machine = all_machines.get(machine_id)
        if not machine:
            continue
        loc = locations.get(machine_id) if machine_id in include_locations else None
        passages.append(_passage(viewer, "machine", machine_id, machine["fleet_ref"],
                                 _machine_text(machine, loc)))

    # locations (current per machine visible to the viewer)
    for machine_id in sorted(include_locations):
        machine = all_machines.get(machine_id)
        loc = locations.get(machine_id)
        if not machine or not loc:
            continue
        passages.append(_passage(
            viewer, "location", loc["id"], machine["fleet_ref"],
            f"Location of machine {machine['fleet_ref']}: {loc['location_type']} at {loc['site_name']} "
            f"since {loc['recorded_at']} (note: {loc.get('note') or 'none'}).",
        ))

    # maintenance schedules (owner)
    if include_schedules:
        from . import maintenance
        as_of = today()
        for schedule in tdb.read("maintenance_schedules", {"ended": False}, order="id"):
            machine = all_machines.get(int(schedule["machine_id"]))
            if not machine:
                continue
            due = maintenance.compute_due(machine, schedule, as_of)
            parts = [f"Maintenance schedule for machine {machine['fleet_ref']} ({machine['machine_class']}):"]
            if schedule.get("interval_hours") is not None:
                parts.append(f"service every {float(schedule['interval_hours']):g} engine hours;")
            if schedule.get("interval_days") is not None:
                parts.append(f"service every {schedule['interval_days']} days;")
            parts.append(f"last service {schedule['last_service_date']} at {float(schedule['last_service_hour_meter']):g} hours;")
            if due.get("next_due_date"):
                parts.append(f"next due date {due['next_due_date']};")
            if due.get("next_due_hour_meter") is not None:
                parts.append(f"next due at hour meter {due['next_due_hour_meter']:g};")
            parts.append(f"machine hour meter {due['current_hour_meter']:g}; status {due['status']} as of {as_of.isoformat()}.")
            passages.append(_passage(viewer, "maintenance_schedule", schedule["id"], machine["fleet_ref"], " ".join(parts)))

    # rates (owner)
    if include_rates:
        rows = tdb.read("rates", {"superseded_by": 0}, order=["machine_class", "-effective_from"])
        seen: set[str] = set()
        for r in rows:
            if r["machine_class"] in seen:
                continue
            seen.add(r["machine_class"])
            passages.append(_passage(
                viewer, "rate", r["id"], r["machine_class"],
                f"Rental rate for {r['machine_class']} in force from {r['effective_from']}: "
                f"hourly {money_str(r['hourly_rate'])} {currency}, daily {money_str(r['daily_rate'])} {currency}, "
                f"weekly {money_str(r['weekly_rate'])} {currency}.",
            ))

    # bookings
    booking_rows = tdb.read("bookings", booking_filter, order="id")
    for b in booking_rows:
        machine = all_machines.get(int(b["machine_id"]))
        fleet_ref = machine["fleet_ref"] if machine else str(b["machine_id"])
        from .bookings import is_overdue
        text = (f"Booking #{b['id']}: machine {fleet_ref}, renter {party_name(b['renter_id'])}, site {b['site_name']}, "
                f"status {b['status']}, expected return {b['expected_return_at']}.")
        if b.get("checked_out_at"):
            text += f" Checked out {b['checked_out_at']} at handover meter {float(b['checkout_hour_meter']):g}."
        if b.get("checked_in_at"):
            text += f" Checked in {b['checked_in_at']} at closing meter {float(b['checkin_hour_meter']):g}."
        if b.get("rental_hours") is not None:
            text += f" Rental hours {float(b['rental_hours']):g}."
        text += f" Overdue: {'yes' if is_overdue(b) else 'no'}."
        if b.get("damage_note"):
            text += f" Damage note: {b['damage_note']}."
        passages.append(_passage(viewer, "booking", b["id"], f"booking-{b['id']}", text))

    # disputes (on visible bookings)
    booking_ids = {int(b["id"]) for b in booking_rows}
    for d in tdb.read("booking_disputes", order="id"):
        if int(d["booking_id"]) not in booking_ids:
            continue
        passages.append(_passage(
            viewer, "dispute", d["id"], f"dispute-{d['id']}",
            f"Dispute #{d['id']} on booking #{d['booking_id']}: status {d['status']}, raised by the {d['raised_by_role']} "
            f"at {d['raised_at']}, reason: {d['reason']}." +
            (f" Decision: {d['decision']} at {d['decided_at']}: {d.get('decision_reason') or ''}." if d.get("decision") else ""),
        ))

    # contracts
    for c in tdb.read("contracts", contract_filter, order="id"):
        machine = all_machines.get(int(c["machine_id"]))
        fleet_ref = machine["fleet_ref"] if machine else str(c["machine_id"])
        text = (f"Rental contract {c['contract_number']} (version {c['version']}): status {c['status']}, renter "
                f"{party_name(c['renter_id'])}, machine {fleet_ref}, site {c['site_name']}, hire {c['hire_start']} to "
                f"{c['hire_end']}, rate basis {c['rate_basis']}, hourly {money_str(c['hourly_rate'])} {currency}, daily "
                f"{money_str(c['daily_rate'])} {currency}, weekly {money_str(c['weekly_rate'])} {currency}, terms: {c['terms']}.")
        if c.get("accepted_version"):
            text += f" Accepted at version {c['accepted_version']} on {c.get('accepted_at')}."
        passages.append(_passage(viewer, "contract", c["id"], c["contract_number"], text))

    # invoices
    for inv in tdb.read("invoices", invoice_filter, order="id"):
        machine = all_machines.get(int(inv["machine_id"]))
        fleet_ref = machine["fleet_ref"] if machine else str(inv["machine_id"])
        figures = invoice_balance_summary(tdb, inv)
        text = (f"Invoice {inv['invoice_number']}: status {figures['status']}, booking #{inv['booking_id']}, machine {fleet_ref}, "
                f"renter {party_name(inv['renter_id'])}, line: {inv['line_description']}, quantity {float(inv['line_quantity']):g}, "
                f"unit rate {money_str(inv['line_unit_rate'])} {currency} ({inv['rate_basis']}), hire subtotal {money_str(inv['hire_subtotal'])} {currency}, "
                f"GST {money_str(inv['gst_amount'])} {currency}, total {money_str(inv['total_amount'])} {currency}, paid {money_str(figures['net_paid'])} {currency}, "
                f"credits {money_str(figures['credits_total'])} {currency}, balance owed {money_str(figures['balance'])} {currency}, issued {inv['issued_at']}.")
        passages.append(_passage(viewer, "invoice", inv["id"], inv["invoice_number"], text))

    return passages


def _state_row(tdb: db.TenantDB, viewer: Viewer) -> dict[str, Any]:
    rows = tdb.read("chat_index_state", {"user_id": viewer.user_id}, limit=1)
    if rows:
        return rows[0]
    now = now_iso()
    row_id = tdb.insert("chat_index_state", {
        "user_id": viewer.user_id, "version": 1, "indexed_version": 0, "indexed_count": 0, "updated_at": now,
    })
    return tdb.get("chat_index_state", row_id)


def rebuild(tenant_id: str, viewer: Viewer) -> int:
    tdb = db.tenant_db(tenant_id)
    passages = build_passages(tdb, viewer)
    name = collection_name(tenant_id, viewer.user_id)
    _vector_block("delete_collection", name, {})
    created = _vector_block("create_collection", name, {})
    if not isinstance(created, dict) or created.get("status") != "success":
        raise unavailable(f"the search index could not be created: {(created or {}).get('error')}")
    if passages:
        out = _vector_block("add", name, {"documents": passages})
        if not isinstance(out, dict) or out.get("status") != "success":
            raise unavailable(f"the search index could not be filled: {(out or {}).get('error')}")
    counted = _vector_block("count", name, {})
    indexed_count = len(passages)
    if isinstance(counted, dict) and counted.get("status") == "success" and counted.get("count") is not None:
        indexed_count = int(counted["count"])
    row = _state_row(tdb, viewer)
    now = now_iso()
    tdb.update_id("chat_index_state", int(row["id"]), {
        "indexed_version": int(row["version"]), "indexed_count": indexed_count, "updated_at": now,
    })
    return indexed_count


def ensure_fresh(tenant_id: str, viewer: Viewer) -> dict[str, Any]:
    tdb = db.tenant_db(tenant_id)
    row = _state_row(tdb, viewer)
    if int(row.get("indexed_version") or 0) != int(row.get("version") or 0):
        rebuild(tenant_id, viewer)
        row = tdb.read("chat_index_state", {"user_id": viewer.user_id}, limit=1)[0]
    return row


def search(tenant_id: str, viewer: Viewer, question: str, k: int = 5) -> list[dict[str, Any]]:
    ensure_fresh(tenant_id, viewer)
    name = collection_name(tenant_id, viewer.user_id)
    out = _vector_block("search", name, {"query": question}, n_results=k)
    if not isinstance(out, dict) or out.get("status") != "success":
        return []
    results = out.get("results") or []
    return [r for r in results if float(r.get("score") or 0) >= MIN_SCORE]


@router.post("/chat/reindex")
def reindex(viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    scope.require_any(viewer, "chat.ask")
    count = rebuild(viewer.tenant_id, viewer)
    from .audit_adapter import log as audit_log

    audit_log(viewer.tenant_id, viewer.user_id, "chat.reindexed", resource_type="chat_index",
              resource_id=viewer.user_id, details={"indexed_count": count})
    return {"indexed_count": count}
