"""Simulated escrow ledger behind a payment interface, and its commission split.

No money moves: the ledger below is in-process and records what an acquiring
provider *would* be asked to do, so the platform can be rehearsed end to end
without a merchant account. The commission rate and the currency are operator
settings read through ``app.money`` -- never a literal in this module, and the
tax treatment is never assumed: it stays ``unset`` until a caller says which.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

from app import formulas, money, money_settings
from app.money import currency, quantize

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "escrow_payments_and_commission_split"
ENTITY = "escrow_payments_and_commission_split"

BLOCK_IDS: List[str] = []
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {}

#: The interface these entries would be posted through. It is a rehearsal
#: double: nothing here reaches a card network or a bank account.
PAYMENT_INTERFACE = "simulated_escrow_ledger"

LEDGER_ACTIONS = ("hold", "release", "refund", "partial_release")
GST_TREATMENTS = ("inclusive", "exclusive", "unset")
HELD_STATE = "held"
RELEASED_STATE = "released"
PARTIAL_STATE = "partially_released"
REFUNDED_STATE = "refunded"
COMPLETED_STATES = ("completed", "complete")
TRUE_WORDS = ("true", "yes", "y", "1", "confirmed", "satisfied", "on")

ZERO = quantize("0")


def _fail(reason: str) -> Dict[str, Any]:
    return {"ok": False, "error": str(reason)}


def _money(payload: Dict[str, Any], *names: str, default: Any = "0") -> Decimal:
    """A declared money field, quantised. Never a rate, never a product."""
    for name in names:
        raw = payload.get(name)
        if raw in (None, ""):
            continue
        try:
            return quantize(raw)
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("%s must be an amount, got %r" % (name, raw))
    return quantize(default)


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in TRUE_WORDS


class _SimulatedLedger:
    """In-process stand-in for an acquiring provider's escrow ledger."""

    def __init__(self) -> None:
        self._entries: List[Dict[str, Any]] = []

    def post(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        self._entries.append(dict(entry))
        return dict(entry)

    def entries(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._entries]

    def state_of(self, booking_id: str) -> str:
        """The last state this interface recorded for a booking."""
        state = ""
        for entry in self._entries:
            if str(entry.get("booking_id") or "") == str(booking_id or ""):
                state = str(entry.get("escrow_state") or state)
        return state


LEDGER = _SimulatedLedger()


def _ledger_id(booking_id: str, action: str, amount: Any, code: str) -> str:
    """Deterministic: the same entry always carries the same ledger id."""
    key = "|".join([str(booking_id), str(action), str(amount), str(code)])
    return "led-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def _escrow_state(data: Dict[str, Any], booking_id: str) -> str:
    """The declared escrow state, else what this ledger last recorded."""
    declared = str(
        data.get("escrow_state") or data.get("ledger_state") or data.get("state") or ""
    ).strip().lower()
    if declared:
        return declared
    return LEDGER.state_of(booking_id) or HELD_STATE


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    reference = str(data.get("reference") or "sample")
    status = str(data.get("status") or "open")
    action = str(
        data.get("ledger_action") or data.get("operation") or "hold"
    ).strip().lower()
    if action not in LEDGER_ACTIONS:
        return _fail(
            "ledger_action must be one of %s, got %r"
            % (", ".join(LEDGER_ACTIONS), action)
        )
    treatment = str(data.get("gst_treatment") or "unset").strip().lower()
    if treatment not in GST_TREATMENTS:
        return _fail(
            "gst_treatment must be one of %s, got %r"
            % (", ".join(GST_TREATMENTS), treatment)
        )
    booking_id = str(data.get("booking_id") or reference)
    try:
        amount = _money(data, "amount_aud", "amount")
    except ValueError as exc:
        return _fail(str(exc))
    if amount < ZERO:
        return _fail("amount_aud must not be negative")
    try:
        code = currency()
        commission_rate = money.rate("platform_commission")
        split_result = formulas.evaluate(
            "commission_split",
            {
                "amount": str(amount),
                "commission_rate": str(commission_rate),
                "payout_eligible": action != "refund",
            },
        )
    except Exception as exc:  # noqa: BLE001 -- a missing setting is a refusal
        return _fail(
            "the payment interface cannot price this entry: %s" % (str(exc)[:160],)
        )
    split = split_result["outputs"]

    state = _escrow_state(data, booking_id)
    confirmed = _flag(data.get("customer_confirmed") or data.get("customer_satisfied"))
    booking_state = str(
        data.get("booking_status") or data.get("status") or ""
    ).strip().lower()

    entry_type = action
    entry_amount = quantize(amount)
    commission = quantize(split["platform_commission"])
    payout = quantize(split["contractor_payout"])
    split_provenance = formulas.provenance(split_result)
    held_total = quantize(amount)
    released = ZERO
    refunded = ZERO
    remaining = held_total
    state_after = HELD_STATE

    if action == "hold":
        if state in (RELEASED_STATE, PARTIAL_STATE):
            return _fail(
                "escrow %s is already released; a new hold needs a new booking"
                % booking_id
            )
        entry_type = "hold"
        released = ZERO
        refunded = ZERO
        remaining = held_total
        state_after = HELD_STATE

    elif action == "release":
        if state != HELD_STATE:
            return _fail("release requires a held escrow; it is %r" % state)
        if not confirmed:
            return _fail(
                "release needs the customer's satisfaction confirmation "
                "(customer_confirmed)"
            )
        if booking_state not in COMPLETED_STATES:
            return _fail(
                "release needs a completed booking; the booking state is %r"
                % (booking_state or "unrecorded",)
            )
        entry_type = "release"
        entry_amount = held_total
        released = held_total
        remaining = ZERO
        state_after = RELEASED_STATE

    elif action == "partial_release":
        if state != HELD_STATE:
            return _fail("partial_release requires a held escrow; it is %r" % state)
        if not confirmed:
            return _fail(
                "partial_release needs the customer's satisfaction confirmation "
                "(customer_confirmed)"
            )
        if booking_state not in COMPLETED_STATES:
            return _fail(
                "partial_release needs a completed booking; the booking state is %r"
                % (booking_state or "unrecorded",)
            )
        try:
            requested = _money(
                data,
                "release_amount_aud",
                "partial_amount_aud",
                "release_amount",
                default=split["contractor_payout"],
            )
        except ValueError as exc:
            return _fail(str(exc))
        if requested <= ZERO:
            return _fail("a partial release must be greater than zero")
        payout_total = quantize(split["contractor_payout"])
        if requested > payout_total:
            return _fail(
                "partial release %s exceeds the contractor payout %s"
                % (requested, payout_total)
            )
        try:
            partial_result = formulas.evaluate(
                "commission_split",
                {
                    "amount": str(quantize(requested)),
                    "commission_rate": str(commission_rate),
                    "payout_eligible": True,
                },
            )
        except Exception as exc:  # noqa: BLE001 -- a formula refusal is data
            return _fail("the payment interface cannot price this entry: %s" % (str(exc)[:160],))
        partial = partial_result["outputs"]
        split_provenance = formulas.provenance(partial_result)
        entry_type = "partial_release"
        entry_amount = quantize(requested)
        commission = quantize(partial["platform_commission"])
        payout = quantize(partial["contractor_payout"])
        released = entry_amount
        remaining = held_total - entry_amount
        state_after = PARTIAL_STATE

    else:  # refund
        if state in (RELEASED_STATE, PARTIAL_STATE):
            return _fail(
                "escrow %s is already released; a refund is not available"
                % booking_id
            )
        try:
            refund_amount = _money(
                data, "refund_amount_aud", "refund_amount", default=str(held_total)
            )
        except ValueError as exc:
            return _fail(str(exc))
        if refund_amount < ZERO:
            return _fail("a refund must not be negative")
        if refund_amount > held_total:
            return _fail(
                "refund %s exceeds the escrowed amount %s"
                % (refund_amount, held_total)
            )
        entry_type = "refund"
        entry_amount = refund_amount
        commission = ZERO
        payout = ZERO
        refunded = refund_amount
        remaining = held_total - refund_amount
        state_after = REFUNDED_STATE

    tax, tax_provenance = _tax(entry_amount, treatment)
    entry: Dict[str, Any] = {
        "reference": reference,
        "status": status,
        "booking_id": booking_id,
        "ledger_id": _ledger_id(booking_id, action, entry_amount, code),
        "ledger_action": action,
        "entry_type": entry_type,
        "amount_aud": str(entry_amount),
        "platform_commission_aud": str(commission),
        "contractor_payout_aud": str(payout),
        "released_amount_aud": str(released),
        "refunded_amount_aud": str(refunded),
        "remaining_held_aud": str(remaining),
        "currency": code,
        "gst_treatment": tax.get("gst_treatment"),
        "tax_aud": str(tax.get("tax_aud")),
        "commission_rate": str(split["commission_rate"]),
        "escrow_state": state_after,
        "customer_confirmed": confirmed,
        "simulated": True,
        "payment_interface": PAYMENT_INTERFACE,
    }
    if tax.get("tax_rate_unset"):
        entry["tax_note"] = "the tax rate is unset, so no tax is attributed"
    entry["formula"] = split_provenance
    LEDGER.post(entry)
    provenance: List[Dict[str, Any]] = [split_provenance]
    if tax_provenance is not None:
        provenance.append(tax_provenance)
    return {"ok": True, "record": entry, "formula": provenance}


def _tax(amount: Any, treatment: str) -> Any:
    """Tax through the formula registry: kernel ``tax_amount``/``net_from_gross``.

    The rate is the operator's declared setting; it is never typed here. An
    unset treatment attributes no tax and cites no formula.
    """
    if treatment == "unset":
        return {"gst_treatment": "unset", "tax_aud": "0.00"}, None
    try:
        rate = str(money_settings.tax_rate())
    except Exception:
        return {"gst_treatment": treatment, "tax_aud": "0.00", "tax_rate_unset": True}, None
    try:
        if treatment == "inclusive":
            result = formulas.evaluate(
                "net_from_gross", {"gross_amount": str(amount), "tax_rate": rate}
            )
            return {
                "gst_treatment": treatment,
                "tax_aud": result["outputs"]["tax"],
            }, formulas.provenance(result)
        result = formulas.evaluate(
            "tax_amount", {"net_amount": str(amount), "tax_rate": rate}
        )
        return {
            "gst_treatment": treatment,
            "tax_aud": result["outputs"]["tax"],
        }, formulas.provenance(result)
    except Exception:
        return {"gst_treatment": treatment, "tax_aud": "0.00", "tax_rate_unset": True}, None
