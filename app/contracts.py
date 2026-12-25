"""Rental contract routes: propose, read, list, change terms, withdraw, accept, refuse, counter, close.

Rates are never typed into a contract: the rate row in force for the machine's class on
hire_start is resolved from the catalogue and its snapshot is stored per version. Only the
side that did not propose the current version may accept, refuse or counter, so a renter's
counter is answered by the owner and nobody accepts what they proposed themselves. Acceptance
carries the version the accepter last saw; a stale seen_version is refused with the change
shown. The other side's e-mail and phone open only once accepted, for that contract only.
A contract keeps the rate and figures it was made with.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, money, notifications, rates, scope, state, validation
from .errors import conflict, field_error, forbidden, not_found
from .money import num
from .scope import Viewer, require_owner
from .timeutil import parse_date

router = APIRouter()

RATE_BASES = ("hourly", "daily", "weekly")
CONTRACT_STATUSES = ("proposed", "accepted", "refused", "withdrawn", "closed")


def _renter_contact(tdb: db.TenantDB, renter_id: str) -> dict[str, Any]:
    rows = tdb.read("customer_contacts", {"user_id": renter_id}, limit=1)
    return rows[0] if rows else {}


def _names(tdb: db.TenantDB, contract: dict[str, Any]) -> dict[str, str]:
    renter = _renter_contact(tdb, contract["renter_id"])
    owner = scope.owner_contact(tdb) or {}
    profile = scope.business_profile(tdb) or {}
    renter_name = renter.get("company_name") or renter.get("name") or ""
    owner_name = profile.get("company_name") or owner.get("name") or ""
    return {"renter_name": renter_name, "owner_name": owner_name}


def _contacts_open(contract: dict[str, Any]) -> bool:
    return contract.get("accepted_version") is not None


def contract_detail(tdb: db.TenantDB, contract: dict[str, Any]) -> dict[str, Any]:
    money.require_contract_locale()
    names = _names(tdb, contract)
    out = {
        "id": contract["id"], "contract_number": contract["contract_number"], "status": contract["status"],
        "renter_id": contract["renter_id"], "machine_id": contract["machine_id"],
        "rate_basis": contract["rate_basis"], "hourly_rate": num(contract["hourly_rate"]),
        "daily_rate": num(contract["daily_rate"]), "weekly_rate": num(contract["weekly_rate"]),
        "hire_start": contract["hire_start"], "hire_end": contract["hire_end"],
        "site_name": contract["site_name"], "terms": contract["terms"], "version": contract["version"],
        "proposed_by": contract["proposed_by"], "accepted_version": contract.get("accepted_version"),
        "accepted_at": contract.get("accepted_at"),
        "renter_name": names["renter_name"], "owner_name": names["owner_name"],
        "renter_email": None, "renter_phone": None, "owner_email": None, "owner_phone": None,
    }
    if _contacts_open(contract):
        renter = _renter_contact(tdb, contract["renter_id"])
        owner = scope.owner_contact(tdb) or {}
        profile = scope.business_profile(tdb) or {}
        out.update({
            "renter_email": renter.get("email"), "renter_phone": renter.get("phone"),
            "owner_email": profile.get("email") or owner.get("email"),
            "owner_phone": profile.get("phone") or owner.get("phone"),
        })
    return out


def contract_list_item(tdb: db.TenantDB, contract: dict[str, Any]) -> dict[str, Any]:
    money.require_contract_locale()
    names = _names(tdb, contract)
    return {
        "id": contract["id"], "contract_number": contract["contract_number"], "status": contract["status"],
        "renter_id": contract["renter_id"], "machine_id": contract["machine_id"],
        "rate_basis": contract["rate_basis"], "hourly_rate": num(contract["hourly_rate"]),
        "daily_rate": num(contract["daily_rate"]), "weekly_rate": num(contract["weekly_rate"]),
        "hire_start": contract["hire_start"], "hire_end": contract["hire_end"],
        "site_name": contract["site_name"], "terms": contract["terms"], "version": contract["version"],
        "proposed_by": contract["proposed_by"], "accepted_version": contract.get("accepted_version"),
        "accepted_at": contract.get("accepted_at"),
        "renter_name": names["renter_name"], "owner_name": names["owner_name"],
    }


def _version_snapshot(contract: dict[str, Any], proposed_by: str, proposed_by_role: str, created_at: str,
                      decision: str, reason: str | None = None) -> dict[str, Any]:
    return {
        "contract_id": contract["id"], "version": contract["version"],
        "proposed_by": proposed_by, "proposed_by_role": proposed_by_role, "created_at": created_at,
        "rate_basis": contract["rate_basis"], "hourly_rate": contract["hourly_rate"],
        "daily_rate": contract["daily_rate"], "weekly_rate": contract["weekly_rate"],
        "rate_effective_from": contract.get("rate_effective_from"), "rate_id": contract.get("rate_id"),
        "hire_start": contract["hire_start"], "hire_end": contract["hire_end"],
        "site_name": contract["site_name"], "terms": contract["terms"],
        "decision": decision, "reason": reason,
    }


def _latest_version_row(tdb: db.TenantDB, contract: dict[str, Any]) -> dict[str, Any] | None:
    rows = tdb.read("contract_versions", {"contract_id": contract["id"], "version": contract["version"]},
                    order="-id", limit=1)
    return rows[0] if rows else None


def _change_shown(tdb: db.TenantDB, contract: dict[str, Any]) -> dict[str, Any]:
    latest = _latest_version_row(tdb, contract)
    return {
        "version": contract["version"],
        "rate_basis": contract["rate_basis"],
        "hourly_rate": num(contract["hourly_rate"]), "daily_rate": num(contract["daily_rate"]),
        "weekly_rate": num(contract["weekly_rate"]),
        "hire_start": contract["hire_start"], "hire_end": contract["hire_end"],
        "site_name": contract["site_name"], "terms": contract["terms"],
        "proposed_by_role": contract.get("proposed_by_role"),
        "changed_at": (latest or {}).get("created_at") or contract.get("updated_at"),
    }


def _proposer_is(viewer: Viewer, contract: dict[str, Any]) -> bool:
    role = contract.get("proposed_by_role")
    if role == "owner":
        return viewer.is_owner
    if role == "renter":
        return viewer.is_renter and contract["renter_id"] == viewer.user_id
    return contract.get("proposed_by") == viewer.user_id


def _notify_other(tenant_id: str, tdb: db.TenantDB, contract: dict[str, Any], sender_role: str,
                  kind: str, subject: str, message: str) -> str | None:
    """Notify the side that is not the sender. sender_role 'owner' -> renter; 'renter' -> owner."""
    if sender_role == "owner":
        return notifications.raise_notice(tenant_id, contract["renter_id"], kind, subject, message)
    owner = scope.owner_contact(tdb)
    if owner:
        return notifications.raise_notice(tenant_id, owner["user_id"], kind, subject, message)
    return None


def _validate_terms(body: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if existing is None or validation.has(body, "rate_basis"):
        if existing is None or "rate_basis" in body:
            out["rate_basis"] = validation.fixed_set(body.get("rate_basis"), "rate_basis", RATE_BASES)
    if existing is None or validation.has(body, "hire_start"):
        out["hire_start"] = parse_date(body.get("hire_start"), "hire_start").isoformat()
    if existing is None or validation.has(body, "hire_end"):
        out["hire_end"] = parse_date(body.get("hire_end"), "hire_end").isoformat()
    if existing is None or validation.has(body, "site_name"):
        out["site_name"] = validation.need_str(body.get("site_name"), "site_name", max_len=200)
    if existing is None or validation.has(body, "terms"):
        out["terms"] = validation.need_str(body.get("terms"), "terms", max_len=8000)
    return out


def _check_dates(hire_start: str, hire_end: str) -> None:
    if hire_end < hire_start:
        raise field_error("hire_end", "the hire end must be on or after the hire start")


@router.post("/contracts")
def create_contract(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "contracts.manage")
    money.require_contract_locale()
    validation.require_fields(body, ["contract_number", "renter_id", "machine_id", "rate_basis", "hire_start", "hire_end", "site_name", "terms"])
    contract_number = validation.need_str(body.get("contract_number"), "contract_number", max_len=80)
    renter_id = validation.need_str(body.get("renter_id"), "renter_id", max_len=128)
    machine_id = validation.parse_id(body.get("machine_id"), "machine_id")
    terms = _validate_terms(body)
    _check_dates(terms["hire_start"], terms["hire_end"])
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        scope.require_renter_contact(tdb, renter_id)
        machine = tdb.get("machines", machine_id)
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        if machine["status"] == "retired":
            raise conflict("a retired machine takes no new work", current_state={"id": machine_id, "status": "retired"})
        if tdb.count("contracts", {"contract_number": contract_number}) > 0:
            raise field_error("contract_number", "another contract already has this contract number")
        rate_row = rates.find_rate(tdb, machine["machine_class"], terms["hire_start"])
        contract_id = tdb.insert("contracts", {
            "contract_number": contract_number, "renter_id": renter_id, "machine_id": machine_id,
            "machine_class": machine["machine_class"], "status": "proposed", "version": 1,
            "proposed_by": viewer.user_id, "proposed_by_role": "owner",
            "accepted_version": None, "accepted_at": None, "refused_at": None, "refusal_reason": None,
            "withdrawn_at": None, "withdraw_reason": None, "closed_at": None, "close_reason": None,
            "acceptance_required": False, "rate_basis": terms["rate_basis"],
            "hourly_rate": rate_row["hourly_rate"], "daily_rate": rate_row["daily_rate"],
            "weekly_rate": rate_row["weekly_rate"], "rate_effective_from": rate_row["effective_from"],
            "rate_id": rate_row["id"], "rate_source": "catalogue",
            "hire_start": terms["hire_start"], "hire_end": terms["hire_end"],
            "site_name": terms["site_name"], "terms": terms["terms"],
            "created_by": viewer.user_id, "created_at": now, "updated_at": now,
        })
        row = tdb.get("contracts", contract_id)
        tdb.insert("contract_versions", _version_snapshot(row, viewer.user_id, "owner", now, "proposed"))
        tdb.add_version("contract", contract_id, "proposed", viewer.user_id, now, new_value=contract_detail(tdb, row))
        tdb.bump_chat_version(now)
        owner_name = _names(tdb, row)["owner_name"] or "The owner"
        fleet_ref = machine["fleet_ref"]
    state.contract_version_proposed(viewer.tenant_id, contract_id, 1)
    notifications.raise_notice(
        viewer.tenant_id, renter_id, "contract_proposed",
        f"Rental contract {contract_number} is ready for your acceptance",
        f"{owner_name} proposed rental contract {contract_number} for machine {fleet_ref} at {terms['site_name']}, "
        f"hire {terms['hire_start']} to {terms['hire_end']}. Sign in to accept, refuse or counter it.",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "contract.proposed", resource_type="contract", resource_id=contract_id,
              details={"contract_number": contract_number, "renter_id": renter_id, "machine_id": machine_id})
    return {
        "id": row["id"], "contract_number": row["contract_number"], "status": row["status"],
        "renter_id": row["renter_id"], "machine_id": row["machine_id"], "rate_basis": row["rate_basis"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "rate_effective_from": row["rate_effective_from"],
        "hire_start": row["hire_start"], "hire_end": row["hire_end"], "site_name": row["site_name"],
        "terms": row["terms"], "version": row["version"], "proposed_by": row["proposed_by"],
        "created_at": row["created_at"],
    }


@router.get("/contracts/{id}")
def read_contract(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    contract_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "contracts.respond")
    tdb = db.tenant_db(viewer.tenant_id)
    contract = scope.require_contract_view(tdb, viewer, contract_id)
    return contract_detail(tdb, contract)


@router.get("/contracts")
def list_contracts(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    scope.require_any(viewer, "contracts.respond")
    status = validation.query_or_none(request, "status")
    if status is not None:
        validation.fixed_set(status, "status", CONTRACT_STATUSES)
    renter_id = validation.query_or_none(request, "renter_id")
    where: dict[str, Any] = {}
    if status is not None:
        where["status"] = status
    if viewer.is_owner:
        if renter_id is not None:
            where["renter_id"] = renter_id
    else:
        if renter_id is not None and renter_id != viewer.user_id:
            return {"contracts": [], "count": 0}
        where["renter_id"] = viewer.user_id
    tdb = db.tenant_db(viewer.tenant_id)
    rows = tdb.read("contracts", where or None, order="-id")
    contracts = [contract_list_item(tdb, c) for c in rows]
    return {"contracts": contracts, "count": len(contracts)}


@router.patch("/contracts/{id}")
def patch_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    money.require_contract_locale()
    contract_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    validation.at_least_one(body, ["rate_basis", "hire_start", "hire_end", "site_name", "terms"],
                            "give at least one term to change")
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = scope.require_contract_view(tdb, viewer, contract_id)
        if contract["status"] != "proposed":
            raise conflict("only an unanswered (proposed) contract can have its terms changed",
                           current_state=contract_detail(tdb, contract))
        if not _proposer_is(viewer, contract):
            raise forbidden("only the side that proposed the current version may change it")
        changes = _validate_terms(body, existing=contract)
        merged = {**contract, **changes}
        _check_dates(merged["hire_start"], merged["hire_end"])
        machine = tdb.get("machines", int(contract["machine_id"]))
        if not machine:
            raise conflict("the contract's machine is no longer in the register", current_state=contract_detail(tdb, contract))
        updates = dict(changes)
        if validation.has(body, "hire_start"):
            rate_row = rates.find_rate(tdb, machine["machine_class"], changes["hire_start"])
            updates.update({
                "hourly_rate": rate_row["hourly_rate"], "daily_rate": rate_row["daily_rate"],
                "weekly_rate": rate_row["weekly_rate"], "rate_effective_from": rate_row["effective_from"],
                "rate_id": rate_row["id"], "rate_source": "catalogue",
            })
        new_version = int(contract["version"]) + 1
        updates.update({
            "version": new_version, "proposed_by": viewer.user_id,
            "proposed_by_role": "owner" if viewer.is_owner else "renter",
            "status": "proposed", "accepted_version": None, "accepted_at": None,
            "acceptance_required": False, "updated_at": now,
        })
        tdb.update_id("contracts", contract_id, updates)
        row = tdb.get("contracts", contract_id)
        tdb.insert("contract_versions", _version_snapshot(row, viewer.user_id, updates["proposed_by_role"], now, "revised", reason))
        tdb.add_version("contract", contract_id, "changed", viewer.user_id, now,
                        old_value=_change_shown(tdb, contract), new_value=_change_shown(tdb, row), reason=reason)
        tdb.bump_chat_version(now)
    state.contract_version_proposed(viewer.tenant_id, contract_id, new_version)
    # Notify the other side (owner changed terms -> renter; renter changed their counter -> owner)
    sender = "owner" if viewer.is_owner else "renter"
    sender_name = "The owner" if viewer.is_owner else "The renter"
    tdb_after = db.tenant_db(viewer.tenant_id)
    _notify_other(viewer.tenant_id, tdb_after, row, sender, "contract_proposed",
                  f"Rental contract {row['contract_number']} was changed (version {new_version})",
                  f"{sender_name} changed the terms of contract {row['contract_number']} to version {new_version}: "
                  f"hire {row['hire_start']} to {row['hire_end']} at {row['site_name']}, basis {row['rate_basis']}. "
                  "Read the contract and accept, refuse or counter it.")
    audit_log(viewer.tenant_id, viewer.user_id, "contract.changed", resource_type="contract", resource_id=contract_id,
              details={"version": new_version, "reason": reason, "changed": sorted(changes)})
    return {
        "id": row["id"], "version": row["version"], "status": row["status"], "rate_basis": row["rate_basis"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "rate_effective_from": row["rate_effective_from"],
        "hire_start": row["hire_start"], "hire_end": row["hire_end"], "site_name": row["site_name"],
        "terms": row["terms"], "updated_at": row["updated_at"],
    }


@router.post("/contracts/{id}/withdraw")
def withdraw_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    contract_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = scope.require_contract_view(tdb, viewer, contract_id)
        if contract["status"] != "proposed":
            raise conflict("only an unanswered (proposed) contract can be withdrawn", current_state=contract_detail(tdb, contract))
        if not _proposer_is(viewer, contract):
            raise forbidden("only the side that proposed the current version may withdraw it")
        tdb.update_id("contracts", contract_id, {
            "status": "withdrawn", "withdrawn_at": now, "withdraw_reason": reason, "updated_at": now,
        })
        row = tdb.get("contracts", contract_id)
        tdb.add_version("contract", contract_id, "withdrawn", viewer.user_id, now,
                        old_value={"status": "proposed"}, new_value={"status": "withdrawn"}, reason=reason)
        tdb.bump_chat_version(now)
        sender = "owner" if viewer.is_owner else "renter"
    state.contract_withdrawn(viewer.tenant_id, contract_id, int(contract["version"]))
    _notify_other(viewer.tenant_id, db.tenant_db(viewer.tenant_id), row, sender, "contract_withdrawn",
                  f"Rental contract {row['contract_number']} was withdrawn",
                  f"Rental contract {row['contract_number']} was withdrawn and takes no more work. Reason: {reason}")
    audit_log(viewer.tenant_id, viewer.user_id, "contract.withdrawn", resource_type="contract", resource_id=contract_id,
              details={"reason": reason})
    return {"id": contract_id, "status": "withdrawn", "withdrawn_at": now}


@router.post("/contracts/{id}/accept")
def accept_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    contract_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["seen_version"])
    seen_version = validation.need_int(body.get("seen_version"), "seen_version", minimum=1)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = scope.require_contract_view(tdb, viewer, contract_id)
        if contract["status"] != "proposed":
            raise conflict("this contract is not waiting for acceptance", current_state=contract_detail(tdb, contract))
        if _proposer_is(viewer, contract):
            raise forbidden("you proposed these terms; only the other side may accept them")
        if seen_version != int(contract["version"]):
            raise conflict(
                f"the terms changed after you last read them: you saw version {seen_version} and the contract is at version {contract['version']}",
                current_state=contract_detail(tdb, contract),
                current_version=int(contract["version"]), seen_version=seen_version,
                change=_change_shown(tdb, contract),
            )
        tdb.update_id("contracts", contract_id, {
            "status": "accepted", "accepted_version": int(contract["version"]), "accepted_at": now,
            "acceptance_required": False, "updated_at": now,
        })
        row = tdb.get("contracts", contract_id)
        tdb.add_version("contract", contract_id, "accepted", viewer.user_id, now,
                        old_value={"status": "proposed"},
                        new_value={"status": "accepted", "accepted_version": row["accepted_version"]})
        tdb.bump_chat_version(now)
        proposer = contract["proposed_by"]
        proposer_role = contract.get("proposed_by_role") or "owner"
        names = _names(tdb, row)
        accepter_name = names["renter_name"] if not viewer.is_owner else names["owner_name"]
        if not accepter_name:
            accepter_name = "The renter" if not viewer.is_owner else "The owner"
    state.contract_accepted(viewer.tenant_id, contract_id, int(row["accepted_version"]))
    notifications.raise_notice(
        viewer.tenant_id, proposer, "contract_accepted",
        f"Rental contract {row['contract_number']} was accepted",
        f"{accepter_name} accepted rental contract {row['contract_number']} at version {row['accepted_version']}.",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "contract.accepted", resource_type="contract", resource_id=contract_id,
              details={"accepted_version": row["accepted_version"]})
    return {"id": contract_id, "status": "accepted", "accepted_version": row["accepted_version"], "accepted_at": now}


@router.post("/contracts/{id}/refuse")
def refuse_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    contract_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = scope.require_contract_view(tdb, viewer, contract_id)
        if contract["status"] != "proposed":
            raise conflict("this contract is not waiting for a decision", current_state=contract_detail(tdb, contract))
        if _proposer_is(viewer, contract):
            raise forbidden("you proposed these terms; only the other side may refuse them")
        tdb.update_id("contracts", contract_id, {
            "status": "refused", "refused_at": now, "refusal_reason": reason, "updated_at": now,
        })
        row = tdb.get("contracts", contract_id)
        tdb.add_version("contract", contract_id, "refused", viewer.user_id, now,
                        old_value={"status": "proposed"}, new_value={"status": "refused"}, reason=reason)
        tdb.bump_chat_version(now)
        proposer = contract["proposed_by"]
    state.contract_refused(viewer.tenant_id, contract_id, int(contract["version"]))
    notifications.raise_notice(
        viewer.tenant_id, proposer, "contract_refused",
        f"Rental contract {row['contract_number']} was refused",
        f"Rental contract {row['contract_number']} was refused. Reason: {reason}",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "contract.refused", resource_type="contract", resource_id=contract_id,
              details={"reason": reason})
    return {"id": contract_id, "status": "refused", "refused_at": now}


@router.post("/contracts/{id}/counter")
def counter_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    money.require_contract_locale()
    contract_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["rate_basis", "hire_start", "hire_end", "site_name", "terms", "seen_version"])
    seen_version = validation.need_int(body.get("seen_version"), "seen_version", minimum=1)
    terms = _validate_terms(body)
    _check_dates(terms["hire_start"], terms["hire_end"])
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = scope.require_contract_view(tdb, viewer, contract_id)
        if contract["status"] != "proposed":
            raise conflict("only an unanswered (proposed) contract can be countered", current_state=contract_detail(tdb, contract))
        if _proposer_is(viewer, contract):
            raise forbidden("you proposed these terms; only the other side may counter them")
        if seen_version != int(contract["version"]):
            raise conflict(
                f"the terms changed after you last read them: you saw version {seen_version} and the contract is at version {contract['version']}",
                current_state=contract_detail(tdb, contract),
                current_version=int(contract["version"]), seen_version=seen_version,
                change=_change_shown(tdb, contract),
            )
        machine = tdb.get("machines", int(contract["machine_id"]))
        if not machine or machine.get("deleted"):
            raise not_found("machine not found")
        rate_row = rates.find_rate(tdb, machine["machine_class"], terms["hire_start"])
        new_version = int(contract["version"]) + 1
        proposer_role = "owner" if viewer.is_owner else "renter"
        updates = {
            **terms, "hourly_rate": rate_row["hourly_rate"], "daily_rate": rate_row["daily_rate"],
            "weekly_rate": rate_row["weekly_rate"], "rate_effective_from": rate_row["effective_from"],
            "rate_id": rate_row["id"], "rate_source": "catalogue", "version": new_version,
            "proposed_by": viewer.user_id, "proposed_by_role": proposer_role, "status": "proposed",
            "accepted_version": None, "accepted_at": None, "acceptance_required": False, "updated_at": now,
        }
        tdb.update_id("contracts", contract_id, updates)
        row = tdb.get("contracts", contract_id)
        tdb.insert("contract_versions", _version_snapshot(row, viewer.user_id, proposer_role, now, "countered"))
        tdb.add_version("contract", contract_id, "countered", viewer.user_id, now,
                        old_value=_change_shown(tdb, contract), new_value=_change_shown(tdb, row))
        tdb.bump_chat_version(now)
        previous_proposer = contract["proposed_by"]
    state.contract_version_proposed(viewer.tenant_id, contract_id, new_version)
    sender_name = "The renter" if not viewer.is_owner else "The owner"
    notifications.raise_notice(
        viewer.tenant_id, previous_proposer, "contract_countered",
        f"Rental contract {row['contract_number']} was countered (version {new_version})",
        f"{sender_name} countered contract {row['contract_number']} with version {new_version}: "
        f"hire {row['hire_start']} to {row['hire_end']} at {row['site_name']}, basis {row['rate_basis']}. "
        "Read the contract and accept, refuse or counter it.",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "contract.countered", resource_type="contract", resource_id=contract_id,
              details={"version": new_version})
    return {
        "id": contract_id, "status": row["status"], "version": new_version, "proposed_by": row["proposed_by"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "rate_effective_from": row["rate_effective_from"],
    }


@router.post("/contracts/{id}/close")
def close_contract(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "contracts.manage")
    contract_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log
    from . import payments

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        contract = tdb.get("contracts", contract_id)
        if not contract:
            raise not_found("contract not found")
        if contract["status"] not in ("proposed", "accepted"):
            raise conflict("only a proposed or accepted contract can be closed", current_state=contract_detail(tdb, contract))
        if contract["status"] == "accepted":
            for invoice in tdb.read("invoices", {"contract_id": contract_id}):
                if invoice["status"] == "cancelled":
                    continue
                summary = payments.invoice_balance_summary(tdb, invoice)
                if summary["balance"] > 0:
                    raise conflict(
                        f"this contract has an unpaid invoice ({invoice['invoice_number']}, balance {summary['balance']})",
                        current_state=contract_detail(tdb, contract),
                    )
            open_bookings = tdb.read("bookings", {
                "machine_id": int(contract["machine_id"]), "renter_id": contract["renter_id"],
                "status": {"in": ["scheduled", "on_hire"]},
            })
            if open_bookings:
                raise conflict("this contract still has an open booking", current_state={"booking_id": open_bookings[0]["id"], "status": open_bookings[0]["status"]})
        old_status = contract["status"]
        tdb.update_id("contracts", contract_id, {
            "status": "closed", "closed_at": now, "close_reason": reason, "updated_at": now,
        })
        row = tdb.get("contracts", contract_id)
        tdb.add_version("contract", contract_id, "closed", viewer.user_id, now,
                        old_value={"status": old_status}, new_value={"status": "closed"}, reason=reason)
        tdb.bump_chat_version(now)
    state.contract_closed(viewer.tenant_id, contract_id, int(contract["version"]))
    notifications.raise_notice(
        viewer.tenant_id, row["renter_id"], "contract_closed",
        f"Rental contract {row['contract_number']} was closed",
        f"Rental contract {row['contract_number']} was closed and takes no more work. Reason: {reason}",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "contract.closed", resource_type="contract", resource_id=contract_id,
              details={"reason": reason, "previous_status": old_status})
    return {"id": contract_id, "status": "closed", "closed_at": now}
