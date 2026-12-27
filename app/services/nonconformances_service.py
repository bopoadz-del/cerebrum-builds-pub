"""Non-conformances: raising, evidence, close-out, take-back, not-a-non-conformance and corrections."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal, require_permission
from app.core.errors import conflict, forbidden, not_found, unprocessable
from app.db import repo
from app.integrations import database_adapter, governance_adapter, rbac_adapter, storage_adapter
from app.services import corrections_service, notifications_service

_RECORD = "non_conformance"
_CLOSE_ACTION = "ncr_close_out"
_NOT_A_NCR_ACTION = "ncr_not_a_ncr"


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "ncr_id": row["id"],
        "pour_id": row["pour_id"],
        "requirement": row["requirement"],
        "kind": row["kind"],
        "status": row["status"],
        "source_inspection_id": row.get("source_inspection_id"),
        "source_break_id": row.get("source_break_id"),
        "raised_by": row["raised_by"],
        "raised_at": clock.iso_datetime(row.get("raised_at")),
        "corrective_action": row.get("corrective_action"),
        "decision_reason": row.get("decision_reason"),
        "decided_by": row.get("decided_by"),
        "decided_at": clock.iso_datetime(row.get("decided_at")),
        "same_person_decision": bool(row.get("same_person_decision")),
        "approval_valid": bool(row.get("approval_valid")),
        "photo_hash": row.get("photo_hash"),
        "photo_filename": row.get("photo_filename"),
        "photo_owner": row.get("photo_owner"),
        "photo_uploaded_at": clock.iso_datetime(row.get("photo_uploaded_at")),
    }


def _read_ncr_in_tx(t: Any, ncr_id: str) -> dict[str, Any]:
    rows = t.read("non_conformances", {"id": ncr_id})
    if not rows:
        raise not_found("Non-conformance not found")
    return rows[0]


def _read_pour_in_tx(t: Any, pour_id: str) -> dict[str, Any]:
    rows = t.read("pours", {"id": pour_id})
    if not rows:
        raise not_found("Pour not found")
    return rows[0]


def _hash_info(customer_id: str, ncr_id: str, photo_hash: str | None) -> tuple[bool, list[str]]:
    if not photo_hash:
        return False, []
    rows = repo.customer_rows("non_conformances", customer_id)
    others = [
        row["id"]
        for row in rows
        if row["id"] != ncr_id and row.get("photo_hash") == photo_hash
    ]
    return bool(others), others


def create_ncr_in_tx(
    t: Any,
    customer_id: str,
    pour_id: str,
    requirement: str,
    kind: str,
    raised_by: str,
    now: datetime,
    *,
    source_inspection_id: str | None = None,
    source_break_id: str | None = None,
) -> dict[str, Any]:
    ncr_id = repo.new_id()
    row = {
        "id": ncr_id,
        "customer_id": customer_id,
        "pour_id": pour_id,
        "requirement": requirement,
        "kind": kind,
        "status": "open",
        "raised_by": raised_by,
        "raised_at": now,
        "source_inspection_id": source_inspection_id,
        "source_break_id": source_break_id,
        "same_person_decision": False,
        "approval_valid": False,
        "updated_at": now,
    }
    t.insert("non_conformances", row)
    return row


def _raise_common(
    principal: Principal,
    pour_id: str,
    requirement: str,
    kind: str,
    *,
    source_inspection_id: str | None = None,
    source_break_id: str | None = None,
    pour_checked: bool = False,
) -> dict[str, Any]:
    if not pour_checked:
        repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.NCR_RAISE)
    clean_requirement = repo.require_text(requirement, "requirement")
    clean_kind = repo.require_choice(kind, policy.NCR_KINDS, "kind")
    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        pour = _read_pour_in_tx(t, pour_id)
        if pour["stage"] in policy.LOCKED_POUR_STAGES:
            raise conflict(
                f"A non-conformance cannot be raised on a pour that is {pour['stage']}"
            )
        row = create_ncr_in_tx(
            t,
            customer_id,
            pour_id,
            clean_requirement,
            clean_kind,
            principal.user_id,
            now,
            source_inspection_id=source_inspection_id,
            source_break_id=source_break_id,
        )
        box.update(
            {
                "ncr_id": row["id"],
                "pour_id": pour_id,
                "requirement": clean_requirement,
                "kind": clean_kind,
                "status": "open",
                "raised_by": principal.user_id,
                "pour_reference": pour["reference"],
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    notifications_service.notify_ncr_raised(
        customer_id,
        box["pour_reference"],
        clean_requirement,
        principal.user_id,
    )
    box.pop("pour_reference", None)
    return box


def raise_nonconformance(principal: Principal, pour_id: str, requirement: str, kind: str) -> dict[str, Any]:
    return _raise_common(principal, pour_id, requirement, kind)


def raise_from_inspection(principal: Principal, inspection_id: str, requirement: str, kind: str) -> dict[str, Any]:
    inspection = repo.resolve_record("inspections", principal.customer_id, inspection_id, "Inspection request")
    result = _raise_common(
        principal,
        inspection["pour_id"],
        requirement,
        kind,
        source_inspection_id=inspection["id"],
    )
    return {
        "ncr_id": result["ncr_id"],
        "pour_id": result["pour_id"],
        "inspection_id": inspection["id"],
        "requirement": result["requirement"],
        "kind": result["kind"],
        "status": result["status"],
        "raised_by": result["raised_by"],
    }


def raise_from_break(principal: Principal, break_id: str, requirement: str, kind: str) -> dict[str, Any]:
    brk = repo.resolve_record("cylinder_breaks", principal.customer_id, break_id, "Cylinder break")
    cylinder_set = repo.resolve_record("cylinder_sets", principal.customer_id, brk["set_id"], "Cylinder set")
    result = _raise_common(
        principal,
        cylinder_set["pour_id"],
        requirement,
        kind,
        source_break_id=brk["id"],
    )
    return {
        "ncr_id": result["ncr_id"],
        "pour_id": result["pour_id"],
        "break_id": brk["id"],
        "requirement": result["requirement"],
        "kind": result["kind"],
        "status": result["status"],
        "raised_by": result["raised_by"],
    }


def list_ncrs(principal: Principal, pour_id: str) -> dict[str, Any]:
    repo.resolve_record("pours", principal.customer_id, pour_id, "Pour")
    require_permission(principal, roles.READ)
    rows = [row for row in repo.customer_rows("non_conformances", principal.customer_id) if row.get("pour_id") == pour_id]
    rows.sort(key=lambda row: (row.get("raised_at"), row.get("id")), reverse=True)
    items = []
    for row in rows:
        item = _serialize(row)
        seen_before, other_ids = _hash_info(principal.customer_id, row["id"], row.get("photo_hash"))
        item["photo_hash_seen_before"] = seen_before
        item["photo_hash_other_ncr_ids"] = other_ids
        item["history"] = repo.history_for(principal.customer_id, _RECORD, row["id"])
        items.append(item)
    return {"non_conformances": items, "total": len(items)}


def get_ncr(principal: Principal, ncr_id: str) -> dict[str, Any]:
    row = repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    require_permission(principal, roles.READ)
    seen_before, other_ids = _hash_info(principal.customer_id, ncr_id, row.get("photo_hash"))
    history = repo.history_for(principal.customer_id, _RECORD, ncr_id)
    return {
        "ncr_id": row["id"],
        "pour_id": row["pour_id"],
        "requirement": row["requirement"],
        "kind": row["kind"],
        "status": row["status"],
        "source_inspection_id": row.get("source_inspection_id"),
        "source_break_id": row.get("source_break_id"),
        "raised_by": row["raised_by"],
        "corrective_action": row.get("corrective_action"),
        "decision_reason": row.get("decision_reason"),
        "decided_by": row.get("decided_by"),
        "decided_at": clock.iso_datetime(row.get("decided_at")),
        "photo_hash": row.get("photo_hash"),
        "photo_filename": row.get("photo_filename"),
        "photo_owner": row.get("photo_owner"),
        "photo_uploaded_at": clock.iso_datetime(row.get("photo_uploaded_at")),
        "photo_hash_seen_before": seen_before,
        "photo_hash_other_ncr_ids": other_ids,
        "approval_valid": bool(row.get("approval_valid")),
        "history": history,
    }


def upload_photo(
    principal: Principal,
    ncr_id: str,
    content: bytes,
    filename: str,
    content_type: str | None,
) -> dict[str, Any]:
    ncr = repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    require_permission(principal, roles.NCR_RAISE)
    if ncr.get("photo_file_id"):
        raise conflict("A photograph or document is already attached; the original is kept and not replaced")
    if ncr["status"] in ("closed", "not_a_non_conformance"):
        raise conflict(f"This non-conformance is {ncr['status']} and takes no further work")
    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise unprocessable("photo is required", field="photo")
    clean_name = (filename or "upload").strip() or "upload"
    customer_id = principal.customer_id
    stored = storage_adapter.store_bytes(
        customer_id,
        bytes(content),
        clean_name,
        owner=principal.user_id,
        ncr_id=ncr_id,
    )
    photo_hash = stored["hash"]
    seen_before, other_ids = _hash_info(customer_id, ncr_id, photo_hash)
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_ncr_in_tx(t, ncr_id)
        if current.get("photo_file_id"):
            raise conflict("A photograph or document is already attached; the original is kept and not replaced")
        if current["status"] in ("closed", "not_a_non_conformance"):
            raise conflict(f"This non-conformance is {current['status']} and takes no further work")
        t.update(
            "non_conformances",
            {
                "photo_file_id": stored["file_id"],
                "photo_hash": photo_hash,
                "photo_filename": stored["filename"],
                "photo_owner": principal.user_id,
                "photo_uploaded_at": now,
                "photo_content_type": content_type or "application/octet-stream",
                "updated_at": now,
            },
            {"id": ncr_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            ncr_id,
            "photo_uploaded",
            "photo_hash",
            "",
            photo_hash,
            f"Photograph uploaded: {stored['filename']}",
            principal.user_id,
            now,
        )
        box.update(
            {
                "ncr_id": ncr_id,
                "photo_hash": photo_hash,
                "photo_filename": stored["filename"],
                "photo_owner": principal.user_id,
                "uploaded_at": clock.iso_datetime(now),
                "photo_hash_seen_before": seen_before,
                "photo_hash_other_ncr_ids": other_ids,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    return box


def get_photo(principal: Principal, ncr_id: str) -> dict[str, Any]:
    row = repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    require_permission(principal, roles.READ)
    file_id = row.get("photo_file_id")
    if not file_id:
        raise not_found("This non-conformance has no photograph attached")
    content, meta = storage_adapter.retrieve_bytes(principal.customer_id, file_id)
    seen_before, other_ids = _hash_info(principal.customer_id, ncr_id, row.get("photo_hash"))
    return {
        "content": content,
        "filename": row.get("photo_filename") or meta.get("filename") or "upload",
        "content_type": row.get("photo_content_type") or "application/octet-stream",
        "hash": row.get("photo_hash"),
        "uploaded_at": clock.iso_datetime(row.get("photo_uploaded_at")),
        "hash_seen_before": seen_before,
        "hash_other_ncr_ids": other_ids,
    }


def close_out(principal: Principal, ncr_id: str, corrective_action: str) -> dict[str, Any]:
    row = repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    require_permission(principal, roles.NCR_CLOSE_OUT)
    clean_action = repo.require_text(corrective_action, "corrective_action")
    if row["status"] == "closed":
        raise conflict("This non-conformance is already closed")
    if row["status"] == "not_a_non_conformance":
        raise conflict("This non-conformance was decided not to be a non-conformance")
    if row["status"] not in ("open", "reapproval_required"):
        raise conflict(f"This non-conformance is {row['status']} and cannot be closed out now")
    if row["kind"] in policy.PHOTO_REQUIRED_KINDS and not row.get("photo_file_id"):
        raise conflict("A strength non-conformance needs a photograph attached before close-out", field="photo")

    customer_id = principal.customer_id
    raiser_id = row["raised_by"]
    same_person = False
    if principal.user_id == raiser_id:
        if rbac_adapter.other_eligible_decider_exists(customer_id, principal.user_id, policy.NCR_CLOSE_OUT_APPROVER_ROLES):
            raise forbidden(
                "The person who raised a non-conformance cannot approve its close-out while another eligible approver exists"
            )
        same_person = True
    else:
        governance_adapter.decide_distinct(
            customer_id,
            _CLOSE_ACTION,
            ncr_id,
            raiser_id,
            principal.user_id,
            approved=True,
            reason=clean_action,
            details={"kind": row["kind"], "corrective_action": clean_action},
        )

    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_ncr_in_tx(t, ncr_id)
        if current["status"] not in ("open", "reapproval_required"):
            raise conflict(f"This non-conformance is {current['status']} and cannot be closed out now")
        if current["kind"] in policy.PHOTO_REQUIRED_KINDS and not current.get("photo_file_id"):
            raise conflict("A strength non-conformance needs a photograph attached before close-out", field="photo")
        pour = _read_pour_in_tx(t, current["pour_id"])
        t.update(
            "non_conformances",
            {
                "status": "closed",
                "corrective_action": clean_action,
                "approval_valid": True,
                "decided_by": principal.user_id,
                "decided_at": now,
                "same_person_decision": bool(same_person),
                "updated_at": now,
            },
            {"id": ncr_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            ncr_id,
            "close_out",
            "status",
            current["status"],
            "closed",
            clean_action,
            principal.user_id,
            now,
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            ncr_id,
            "close_out",
            "same_person_decision",
            "",
            "true" if same_person else "false",
            clean_action,
            principal.user_id,
            now,
        )
        box.update(
            {
                "ncr_id": ncr_id,
                "status": "closed",
                "corrective_action": clean_action,
                "decided_by": principal.user_id,
                "decided_at": clock.iso_datetime(now),
                "approval_valid": True,
                "same_person_decision": bool(same_person),
                "pour_reference": pour["reference"],
                "raised_by": current["raised_by"],
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    notifications_service.notify_ncr_closed(
        customer_id,
        box["pour_reference"],
        principal.user_id,
        box["raised_by"],
    )
    box.pop("pour_reference", None)
    box.pop("raised_by", None)
    return box


def take_back_close_out(principal: Principal, ncr_id: str, reason: str) -> dict[str, Any]:
    repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    require_permission(principal, roles.NCR_TAKE_BACK)
    clean_reason = repo.require_text(reason, "reason")
    customer_id = principal.customer_id
    now = repo.now()

    def work(t: Any) -> dict[str, Any]:
        current = _read_ncr_in_tx(t, ncr_id)
        if current["status"] != "closed" or not bool(current.get("approval_valid")):
            raise conflict("Only a closed non-conformance whose close-out approval still stands can be taken back")
        t.update(
            "non_conformances",
            {"status": "reapproval_required", "approval_valid": False, "updated_at": now},
            {"id": ncr_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            ncr_id,
            "take_back",
            "status",
            "closed",
            "reapproval_required",
            clean_reason,
            principal.user_id,
            now,
        )
        return current

    database_adapter.run_and_retry(work, customer_id)
    corrections_service.audit_take_back(
        customer_id,
        principal,
        _RECORD,
        ncr_id,
        "approval_take_back",
        "closed",
        "reapproval_required",
        clean_reason,
    )
    return {
        "ncr_id": ncr_id,
        "status": "reapproval_required",
        "approval_valid": False,
        "reason": clean_reason,
        "taken_back_by": principal.user_id,
        "taken_back_at": clock.iso_datetime(now),
    }


def not_a_nonconformance(principal: Principal, ncr_id: str, reason: str) -> dict[str, Any]:
    row = repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    require_permission(principal, roles.NCR_NOT_A_NCR)
    clean_reason = repo.require_text(reason, "reason")
    if row["status"] in ("closed", "not_a_non_conformance"):
        raise conflict("This non-conformance has already ended and cannot be decided again")
    customer_id = principal.customer_id
    raiser_id = row["raised_by"]
    same_person = False
    if principal.user_id == raiser_id:
        if rbac_adapter.other_eligible_decider_exists(customer_id, principal.user_id, policy.NCR_DECIDER_ROLES):
            raise forbidden(
                "The person who raised a non-conformance cannot decide it is not one while another eligible decider exists"
            )
        same_person = True
    else:
        governance_adapter.decide_distinct(
            customer_id,
            _NOT_A_NCR_ACTION,
            ncr_id,
            raiser_id,
            principal.user_id,
            approved=False,
            reason=clean_reason,
            details={"decision": "not_a_non_conformance"},
        )

    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_ncr_in_tx(t, ncr_id)
        if current["status"] in ("closed", "not_a_non_conformance"):
            raise conflict("This non-conformance has already ended and cannot be decided again")
        t.update(
            "non_conformances",
            {
                "status": "not_a_non_conformance",
                "approval_valid": False,
                "decision_reason": clean_reason,
                "decided_by": principal.user_id,
                "decided_at": now,
                "same_person_decision": bool(same_person),
                "updated_at": now,
            },
            {"id": ncr_id},
        )
        repo.insert_history(
            t,
            customer_id,
            _RECORD,
            ncr_id,
            "decision",
            "status",
            current["status"],
            "not_a_non_conformance",
            clean_reason,
            principal.user_id,
            now,
        )
        box.update(
            {
                "ncr_id": ncr_id,
                "status": "not_a_non_conformance",
                "reason": clean_reason,
                "decided_by": principal.user_id,
                "decided_at": clock.iso_datetime(now),
                "same_person_decision": bool(same_person),
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    return box


def correct_ncr(
    principal: Principal,
    ncr_id: str,
    field: str,
    new_value: str,
    reason: str,
) -> dict[str, Any]:
    row = repo.resolve_record("non_conformances", principal.customer_id, ncr_id, "Non-conformance")
    corrections_service.require_whitelisted(_RECORD, field)
    clean_reason = repo.require_text(reason, "reason")
    pour = repo.resolve_record("pours", principal.customer_id, row["pour_id"], "Pour")
    locked_now = (
        row["status"] in ("closed", "not_a_non_conformance")
        or pour["stage"] in policy.LOCKED_POUR_STAGES
    )
    corrections_service.authorize(principal, _RECORD, entered_by=row.get("raised_by"), locked=locked_now)
    if field == "kind":
        parsed: Any = corrections_service.choice_value(new_value, policy.NCR_KINDS)
    else:
        parsed = corrections_service.text_value(new_value)
    customer_id = principal.customer_id
    now = repo.now()
    box: dict[str, Any] = {}

    def work(t: Any) -> None:
        current = _read_ncr_in_tx(t, ncr_id)
        current_pour = _read_pour_in_tx(t, current["pour_id"])
        locked = (
            current["status"] in ("closed", "not_a_non_conformance")
            or current_pour["stage"] in policy.LOCKED_POUR_STAGES
        )
        corrections_service.authorize(principal, _RECORD, entered_by=current.get("raised_by"), locked=locked)
        old_value = current.get(field)
        corrections_service.require_change(old_value, parsed)
        t.update("non_conformances", {field: parsed, "updated_at": now}, {"id": ncr_id})
        entry_id = corrections_service.write_history(
            t,
            customer_id,
            _RECORD,
            ncr_id,
            field,
            old_value,
            parsed,
            clean_reason,
            principal,
            now,
        )
        approval_invalidated = False
        if current["status"] == "closed" or bool(current.get("approval_valid")):
            t.update(
                "non_conformances",
                {"status": "reapproval_required", "approval_valid": False, "updated_at": now},
                {"id": ncr_id},
            )
            repo.insert_history(
                t,
                customer_id,
                _RECORD,
                ncr_id,
                "approval_invalidated",
                "status",
                current["status"],
                "reapproval_required",
                clean_reason,
                principal.user_id,
                now,
            )
            approval_invalidated = True
        box.update(
            {
                "correction_id": entry_id,
                "ncr_id": ncr_id,
                "field": field,
                "old_value": repo.as_text(old_value),
                "new_value": repo.as_text(parsed),
                "reason": clean_reason,
                "changed_by": principal.user_id,
                "changed_at": clock.iso_datetime(now),
                "approval_invalidated": approval_invalidated,
                "_locked": locked,
            }
        )

    database_adapter.run_and_retry(work, customer_id)
    if box.get("_locked"):
        corrections_service.audit_locked(
            customer_id,
            principal,
            _RECORD,
            ncr_id,
            field,
            box["old_value"],
            box["new_value"],
            clean_reason,
        )
    box.pop("_locked", None)
    return box
