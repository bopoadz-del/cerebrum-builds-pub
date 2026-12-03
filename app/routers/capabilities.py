"""Capability HTTP routes.

The route owns persistence: it validates the declared contract, asks the
handler for the domain result, and only then writes the record under the
tenant resolved from the authenticated principal.
"""

from __future__ import annotations

import importlib
import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from app import store
from app.models import MODELS, entity_of, fields_for, validate
from app.money_settings import MoneySettingMissing
from app.tenancy import Principal, require_principal

router = APIRouter()


def _handler(capability_id: str):
    module = importlib.import_module("app.actions." + capability_id.replace("-", "_"))
    return module.handle


def _latest(entity: str, tenant_id: str, where: Optional[str] = None, params=()) -> Optional[Dict[str, Any]]:
    try:
        rows = store.query(entity, tenant_id=tenant_id, where=where, params=params, order_by="id desc", limit=1)
    except Exception:
        return None
    return rows[0] if rows else None


def _settings_for(tenant_id: str, contract: str) -> Dict[str, Any]:
    """Settings for THIS contract; an unscoped request uses the latest one.

    Settings for another contract are never applied to this one -- a
    cross-contract bleed is the difference between a configured figure and
    an invented one.
    """
    try:
        if contract:
            rows = store.query(
                "commercial_settings_control",
                tenant_id=tenant_id,
                where="contract_reference = ?",
                params=(contract,),
                order_by="id desc",
                limit=1,
            )
        else:
            rows = store.query(
                "commercial_settings_control",
                tenant_id=tenant_id,
                order_by="id desc",
                limit=1,
            )
    except Exception:
        return {}
    return rows[0] if rows else {}


def _sum_for_contract(entity: str, tenant_id: str, contract: str, column: str) -> float:
    """Total of one money column across a contract's records."""
    try:
        rows = store.query(
            entity,
            tenant_id=tenant_id,
            where="contract_reference = ?",
            params=(contract,),
        )
    except Exception:
        return 0.0
    total = 0.0
    for row in rows:
        try:
            total += float(row.get(column) or 0)
        except (TypeError, ValueError):
            continue
    return total


def _contract_certificate_totals(tenant_id: str, contract: str) -> Dict[str, Any]:
    """Certificates issued for a contract and their certified net total.

    The billing figure is measured from the platform's own ledger; the
    handler never invents a certificate count or an amount.
    """
    try:
        rows = store.query(
            "interim_payment_certificates",
            tenant_id=tenant_id,
            where="contract_reference = ?",
            params=(contract,),
            order_by="id asc",
        )
    except Exception:
        rows = []
    # A certificate moves through review/approve/issue as successive rows for
    # one certificate number; bill the certificate once, at its latest state.
    latest: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        latest[str(row.get("certificate_number") or "")] = row
    total = 0.0
    for row in latest.values():
        try:
            total += float(row.get("net_amount") or 0)
        except (TypeError, ValueError):
            continue
    return {"certificates_billed": len(latest), "certified_total": total}


def _enrich(capability_id: str, payload: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
    """Supply tenant-scoped context the handler may not read for itself."""
    enriched = dict(payload)
    # Resolved from the authenticated principal only; a caller-supplied
    # tenant id never reaches the handler.
    enriched["tenant_id"] = tenant_id
    contract = str(payload.get("contract_reference") or "")
    if capability_id in (
        "interim_payment_certificates",
        "commercial_settings_control",
        "retention_ledger",
        "delay_damages_deduction",
    ):
        settings = _settings_for(tenant_id, contract)
        # The route is authoritative for the contract's settings: a caller
        # cannot post its own figures into a read, and another contract's
        # settings are never applied to this one.
        if settings:
            enriched["settings"] = settings
        else:
            enriched.pop("settings", None)

    if capability_id == "interim_payment_certificates":
        number = str(payload.get("certificate_number") or "")
        if number:
            existing = _latest(
                "interim_payment_certificates",
                tenant_id,
                "certificate_number = ?",
                (number,),
            )
            if existing:
                for key in (
                    "status",
                    "status_trail",
                    "previously_certified_amount",
                    "retention_balance",
                    "completion_date",
                    "valuation_date",
                    "measured_amount",
                    "boq_lines",
                    "gross_amount",
                    "client_reviewer",
                    "signoff_status",
                ):
                    if enriched.get(key) in (None, ""):
                        enriched[key] = existing.get(key)
        ledger = _latest("retention_ledger", tenant_id, "contract_reference = ?", (contract,)) if contract else None
        if ledger and "prior_balance" not in enriched:
            enriched["prior_balance"] = ledger.get("retention_balance")
        if contract and "prior_deducted" not in enriched:
            enriched["prior_deducted"] = _sum_for_contract(
                "delay_damages_deduction", tenant_id, contract, "deduction_amount"
            )

    if capability_id == "retention_ledger" and contract and "previous_balance" not in enriched:
        ledger = _latest("retention_ledger", tenant_id, "contract_reference = ?", (contract,))
        if ledger:
            enriched["previous_balance"] = ledger.get("retention_balance")

    if capability_id == "delay_damages_deduction" and contract and "previously_deducted" not in enriched:
        enriched["previously_deducted"] = _sum_for_contract(
            "delay_damages_deduction", tenant_id, contract, "deduction_amount"
        )

    if capability_id == "certificate_view_and_export":
        reference = str(payload.get("certificate_reference") or "")
        certificate = _latest(
            "interim_payment_certificates",
            tenant_id,
            "certificate_number = ?",
            (reference,),
        ) if reference else None
        if certificate and "certificate" not in enriched:
            enriched["certificate"] = certificate

    if capability_id == "billing":
        reference = str(payload.get("certificate_reference") or "")
        certificate = (
            _latest(
                "interim_payment_certificates",
                tenant_id,
                "certificate_number = ?",
                (reference,),
            )
            if reference
            else None
        )
        contract = str((certificate or {}).get("contract_reference") or "")
        if contract:
            enriched.update(_contract_certificate_totals(tenant_id, contract))

    if capability_id == "client_reviewer_signoff":
        reference = str(payload.get("certificate_reference") or "")
        previous = (
            _latest(
                "client_reviewer_signoff",
                tenant_id,
                "certificate_reference = ?",
                (reference,),
            )
            if reference
            else None
        )
        if previous:
            # The stored routing is the durable record of when sign-off went
            # out; a response cannot lose it across a restart.
            if enriched.get("routed_at") in (None, ""):
                enriched["routed_at"] = previous.get("routed_at")
            if not enriched.get("client_reviewer"):
                enriched["client_reviewer"] = previous.get("client_reviewer")

    if capability_id == "audit":
        try:
            rows = store.list_all("audit", tenant_id)
            enriched["persisted_audit"] = list(rows)
        except Exception:
            enriched["persisted_audit"] = []

    return enriched


def _settle_certificate(stored: Dict[str, Any], tenant_id: str) -> None:
    """Carry an issued certificate's retention and delay damages into the
    contract's running ledgers, so the next certificate starts from them.

    One issue writes one ledger entry per component: a re-issue of the same
    certificate finds its entry and writes nothing.
    """
    if str(stored.get("certificate_action") or "") != "issue":
        return
    contract = str(stored.get("contract_reference") or "")
    certificate = str(stored.get("certificate_number") or "")
    if not contract or not certificate:
        return
    settings = _settings_for(tenant_id, contract)

    retention = float(stored.get("retention_amount") or 0)
    if retention > 0:
        existing = _latest(
            "retention_ledger",
            tenant_id,
            "certificate_reference = ?",
            (certificate,),
        )
        if existing is None:
            balance = float(stored.get("retention_balance") or retention)
            prior = max(balance - retention, 0.0)
            try:
                from app import rates as _rates
                from app.formulas import KERNEL_RETENTION_LABEL, retention_withheld

                percentage = float(settings.get("retention_percentage") or 0)
                cap = float(settings.get("retention_cap") or 0)
                # The cap verdict is the kernel's answer for this contract's
                # terms, not a constant stamped onto the row.
                _rates.declare(_rates.RETENTION_PERCENTAGE, percentage)
                computed = retention_withheld(
                    float(stored.get("measured_amount") or 0),
                    _rates.RETENTION_PERCENTAGE,
                    cap,
                    prior,
                )
                store.save(
                    "retention_ledger",
                    {
                        "contract_reference": contract,
                        "certificate_reference": certificate,
                        "certified_amount": float(stored.get("measured_amount") or 0),
                        "retention_percentage": percentage,
                        "retention_withheld": retention,
                        "retention_released": 0.0,
                        "retention_balance": balance,
                        "previous_balance": prior,
                        "retention_cap": cap,
                        "release_trigger": str(
                            settings.get("retention_release_trigger") or "on_issue"
                        ),
                        "cap_applied": bool(computed.get("cap_applied")),
                        "ledger_action": "calculate",
                        "authority_label": KERNEL_RETENTION_LABEL,
                    },
                    tenant_id,
                )
            except Exception:
                pass

    damages = float(stored.get("delay_damages_amount") or 0)
    if damages > 0:
        existing = _latest(
            "delay_damages_deduction",
            tenant_id,
            "certificate_reference = ?",
            (certificate,),
        )
        if existing is None:
            try:
                from app.formulas import KERNEL_DELAY_LABEL, delay_damages

                completion = str(stored.get("completion_date") or "")
                period_end = str(stored.get("valuation_date") or "")
                rate = float(settings.get("delay_damages_rate") or 0)
                cap = float(settings.get("delay_damages_cap") or 0)
                # What earlier certificates already charged for this contract
                # is measured from the ledger, never assumed to be zero.
                previously = _sum_for_contract(
                    "delay_damages_deduction", tenant_id, contract, "deduction_amount"
                )
                computed = delay_damages(
                    completion,
                    period_end,
                    rate,
                    cap,
                    previously,
                    settings.get("delay_damages_grace_days"),
                )
                store.save(
                    "delay_damages_deduction",
                    {
                        "contract_reference": contract,
                        "certificate_reference": certificate,
                        "completion_date": completion,
                        "period_end_date": period_end,
                        "delay_damages_rate": rate,
                        "delay_damages_cap": cap,
                        "previously_deducted": previously,
                        "days_late": computed["days_late"],
                        "deduction_amount": damages,
                        "damages_due": computed["damages_due"],
                        "incremental_due": computed["incremental_due"],
                        "cap_remaining": computed["cap_remaining"],
                        "cap_remaining_after": computed["cap_remaining_after"],
                        "cap_reached": bool(computed["cap_reached"]),
                        "traced_completion_date": computed["traced_completion_date"],
                        "deduction_action": "calculate",
                        "authority_label": KERNEL_DELAY_LABEL,
                    },
                    tenant_id,
                )
            except Exception:
                pass


def _route_signoff(
    stored: Dict[str, Any],
    tenant_id: str,
    request: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Persist the sign-off hand-off the certificate handler requested.

    On issue the certificate handler emits ``signoff_request``; on a
    recorded response it emits the response request. This route turns that
    request into the client_reviewer_signoff record and its notification, so
    the hand-off happens without the caller invoking a second capability.
    Existing routing is not duplicated.
    """
    request = dict(request or {})
    certificate = str(
        request.get("certificate_reference") or stored.get("certificate_number") or ""
    )
    if not certificate:
        return None
    action = str(
        request.get("signoff_action") or stored.get("certificate_action") or ""
    )
    if action not in ("route", "record_response"):
        return None
    existing = _latest(
        "client_reviewer_signoff",
        tenant_id,
        "certificate_reference = ?",
        (certificate,),
    )
    if action == "route" and existing is not None:
        return existing
    from app.actions.client_reviewer_signoff import handle as signoff_handle

    decision = str(
        request.get("signoff_decision") or stored.get("client_response") or "pending"
    )
    answer = signoff_handle(
        {
            "certificate_reference": certificate,
            "client_reviewer": str(
                request.get("client_reviewer")
                or stored.get("client_reviewer")
                or "client-reviewer"
            ),
            "signoff_action": action,
            "signoff_decision": decision,
            "response_note": str(
                request.get("response_note") or stored.get("note") or ""
            ),
        }
    )
    if not isinstance(answer, dict) or answer.get("ok") is False:
        return None
    record = dict(answer.get("record") or {})
    if existing is not None:
        record["routed_at"] = record.get("routed_at") or existing.get("routed_at")
    try:
        return store.save("client_reviewer_signoff", record, tenant_id)
    except Exception:
        return None


def _apply_signoff_to_certificate(
    signoff: Dict[str, Any], tenant_id: str
) -> None:
    """A recorded client response lands on the certificate itself.

    The sign-off entity keeps the delivery trail; the certificate carries the
    reviewer's response and the resulting sign-off status, so an operator
    reading the certificate sees the answer without joining two lists.
    """
    if str(signoff.get("signoff_action") or "") != "record_response":
        return
    reference = str(signoff.get("certificate_reference") or "")
    if not reference:
        return
    certificate = _latest(
        "interim_payment_certificates",
        tenant_id,
        "certificate_number = ?",
        (reference,),
    )
    if not certificate:
        return
    update = {
        "client_response": str(signoff.get("signoff_decision") or "pending"),
        "signoff_status": "client_responded",
    }
    if signoff.get("client_reviewer"):
        update["client_reviewer"] = str(signoff.get("client_reviewer"))
    try:
        store.update(
            "interim_payment_certificates",
            int(certificate["id"]),
            update,
            tenant_id,
        )
    except Exception:
        pass


def _rejection(field: str, reason: str, allowed=None) -> JSONResponse:
    headers = {"X-Rejected-Field": json.dumps(field)}
    if reason:
        headers["X-Rejection-Reason"] = str(reason)
    if allowed:
        headers["X-Allowed-Values"] = json.dumps(list(allowed))
    body = {
        "ok": False,
        "rejected_field": field,
        "rejection_reason": reason,
        "allowed_values": list(allowed) if allowed else None,
        "error": "%s: %s" % (field, reason),
    }
    return JSONResponse(status_code=422, content=body, headers=headers)


@router.post("/v1/{capability_id}")
def create_record(
    capability_id: str,
    payload: Dict[str, Any],
    principal: Principal = Depends(require_principal),
):
    if capability_id not in MODELS:
        raise HTTPException(status_code=404, detail="unknown capability: %s" % capability_id)

    rejected = validate(capability_id, payload)
    if rejected is not None:
        field, reason, allowed = rejected
        return _rejection(field, reason, allowed)

    enriched = _enrich(capability_id, payload, principal.tenant_id)
    try:
        answer = _handler(capability_id)(enriched)
    except MoneySettingMissing as exc:
        # A money path with no operator setting refuses; it never answers
        # with an invented currency, rate or amount.
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "error_kind": "unavailable",
                "error": str(exc),
                "missing_setting": str(exc),
            },
        )
    except Exception as exc:  # a handler crash is a refusal, never a stored row
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)},
        )

    if not isinstance(answer, dict):
        return JSONResponse(status_code=500, content={"ok": False, "error": "handler returned no mapping"})
    if answer.get("ok") is False:
        return JSONResponse(status_code=200, content=answer)

    # A read is answered from the stored version; it does not create one.
    if capability_id == "commercial_settings_control" and str(
        payload.get("settings_action") or "set"
    ) == "get":
        record = answer.get("record") or {}
        return {"ok": True, "record": record, "id": record.get("id")}

    merged = dict(payload)
    record = answer.get("record") or {}
    for key, value in record.items():
        if key == "id":
            continue
        if value is not None:
            merged[key] = value
    try:
        stored = store.save(entity_of(capability_id), merged, principal.tenant_id)
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "persist failed: %s: %s" % (type(exc).__name__, exc)},
        )
    if capability_id == "interim_payment_certificates":
        _settle_certificate(stored, principal.tenant_id)
        routed = _route_signoff(
            stored,
            principal.tenant_id,
            record.get("signoff_request") if isinstance(record, dict) else None,
        )
        if routed:
            stored["signoff_record"] = routed
    if capability_id == "client_reviewer_signoff":
        _apply_signoff_to_certificate(stored, principal.tenant_id)
    return {"ok": True, "stored": stored, "record": stored, "id": stored.get("id")}


@router.get("/v1/{capability_id}")
def list_records(capability_id: str, principal: Principal = Depends(require_principal)):
    if capability_id not in MODELS:
        raise HTTPException(status_code=404, detail="unknown capability: %s" % capability_id)
    rows = store.list_all(entity_of(capability_id), principal.tenant_id)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/v1/{capability_id}/{record_id}")
def get_record(capability_id: str, record_id: int, principal: Principal = Depends(require_principal)):
    if capability_id not in MODELS:
        raise HTTPException(status_code=404, detail="unknown capability: %s" % capability_id)
    row = store.get(entity_of(capability_id), record_id, principal.tenant_id)
    if row is None:
        raise HTTPException(status_code=404, detail="record not found")
    return {"ok": True, "record": row, "id": row.get("id")}
