"""Interim payment certificate.

SCOPE
READS:  caller input; the commercial settings the route resolves for the
        contract; previously certified/retained figures supplied as context.
WRITES: caller output only -- the record is persisted by the HTTP route
        under the authenticated tenant.
NEVER:  store writes from the handler, network egress, assumed rates.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from app import rates
from app.actions._support import ok, refuse, settings_of, text, trail
from app.formulas import (
    KERNEL_DELAY_LABEL,
    KERNEL_RETENTION_LABEL,
    KERNEL_TAX_LABEL,
    delay_damages,
    line_value,
    money,
    net_payable,
    next_status,
    parse_lines,
    retention_withheld,
    tax_amount,
)

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "interim_payment_certificates"
ENTITY = "interim_payment_certificates"
BLOCK_IDS = []

VALID_ACTIONS = ("raise", "review", "approve", "issue", "record_response")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("certificate_action") or "raise")
    if action not in VALID_ACTIONS:
        return refuse("unknown certificate action: %s" % action)

    settings = settings_of(payload)
    lines = parse_lines(payload.get("boq_lines"))
    measured = line_value(lines) if lines else _number(payload.get("measured_amount"))
    previously = _number(payload.get("previously_certified_amount"))
    gross = _number(payload.get("gross_amount")) or measured

    prior_balance = _number(payload.get("prior_balance"))
    retention_cap = _number(settings.get("retention_cap"))
    supplied_rate = settings.get(
        "retention_percentage", payload.get("retention_percentage")
    )
    if supplied_rate in (None, ""):
        # No retention term has been configured for this contract: nothing
        # is withheld. The rate is never assumed; a configured rate is
        # declared under its stable name and resolved by the accessor.
        retained = {
            "retention_withheld": money(0.0),
            "retention_balance": money(prior_balance),
            "cap_applied": False,
            "authority_label": KERNEL_RETENTION_LABEL,
        }
    else:
        try:
            rates.declare(rates.RETENTION_PERCENTAGE, supplied_rate)
        except ValueError as exc:
            return refuse(str(exc))
        retained = retention_withheld(
            measured, rates.RETENTION_PERCENTAGE, retention_cap, prior_balance
        )

    completion = payload.get("completion_date") or settings.get("completion_date")
    period_end = payload.get("valuation_date") or payload.get("certificate_period")
    prior_deducted = _number(payload.get("prior_deducted"))
    damages = delay_damages(
        completion,
        period_end,
        _number(settings.get("delay_damages_rate")),
        _number(settings.get("delay_damages_cap")),
        prior_deducted,
        settings.get("delay_damages_grace_days"),
    )

    vat_rate = _number(settings.get("vat_rate"))
    vat_enabled = bool(settings.get("vat_enabled"))
    vat = tax_amount(net_payable(measured, retained["retention_withheld"], damages["deduction_amount"], 0), vat_rate) if vat_enabled else 0.0
    net = net_payable(measured, retained["retention_withheld"], damages["deduction_amount"], vat)

    current = text(payload.get("status") or "draft")
    status = next_status(current, action)
    if status is None:
        return refuse("certificate in status %s cannot move by %s" % (current, action))

    entries = trail(payload.get("status_trail"))
    entries.append(
        {
            "status": status,
            "action": action,
            "actor": text(payload.get("actor") or "system"),
            "role": text(payload.get("actor_role") or "quantity_surveyor"),
            "at": _now(),
            "note": text(payload.get("note")),
        }
    )

    signoff_status = text(payload.get("signoff_status") or "not_routed")
    signoff_request = None
    if action in ("issue", "record_response"):
        # The hand-off is part of this capability's outcome, not a second job
        # for the caller: the route persists this request as the
        # client_reviewer_signoff record for the certificate.
        signoff_request = {
            "certificate_reference": text(payload.get("certificate_number")),
            "client_reviewer": text(payload.get("client_reviewer")),
            "signoff_action": "route" if action == "issue" else "record_response",
            "signoff_decision": (
                "pending"
                if action == "issue"
                else text(payload.get("client_response") or "pending")
            ),
            "response_note": text(payload.get("note")),
        }
    if action == "issue":
        signoff_status = "routed_to_client_reviewer"
        entries.append(
            {
                "status": "signoff_routed",
                "action": "route_signoff",
                "actor": "system",
                "role": "procedure",
                "at": _now(),
                "note": "client reviewer sign-off routed on issue",
            }
        )

    record = {
        "id": payload.get("id"),
        "certificate_number": text(payload.get("certificate_number")),
        "contract_reference": text(payload.get("contract_reference")),
        "certificate_period": text(payload.get("certificate_period")),
        "valuation_date": text(payload.get("valuation_date")),
        "completion_date": text(completion),
        "boq_lines": text(payload.get("boq_lines")),
        "measured_amount": measured,
        "previously_certified_amount": previously,
        "gross_amount": gross,
        "retention_amount": retained["retention_withheld"],
        "retention_balance": retained["retention_balance"],
        "delay_damages_amount": damages["deduction_amount"],
        "vat_amount": vat,
        "net_amount": net,
        "status": status,
        "status_trail": json.dumps(entries, sort_keys=True),
        "certificate_action": action,
        "actor": text(payload.get("actor") or "system"),
        "actor_role": text(payload.get("actor_role") or "quantity_surveyor"),
        "client_reviewer": text(payload.get("client_reviewer")),
        "client_response": text(payload.get("client_response") or "pending"),
        "signoff_status": signoff_status,
        "signoff_request": signoff_request,
        "note": text(payload.get("note")),
        "retention_authority_label": retained["authority_label"],
        "delay_damages_authority_label": damages["authority_label"],
        "vat_authority_label": KERNEL_TAX_LABEL if vat_enabled else "layer 2: contract settings",
        "authority_label": (
            "%s; retention %s; VAT %s"
            % (KERNEL_DELAY_LABEL, KERNEL_RETENTION_LABEL, KERNEL_TAX_LABEL)
            if vat_enabled
            else "%s; retention %s" % (KERNEL_DELAY_LABEL, KERNEL_RETENTION_LABEL)
        ),
    }
    return ok(record)
