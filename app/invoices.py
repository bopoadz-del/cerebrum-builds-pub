"""Versioned invoice generation, reading, listing and correction.

An invoice shows customer, contractor, job, agreed price, platform fee, VAT on
the whole price and contractor net in AED with the fils rounding rule stated.
Once issued it is immutable; a correction never edits the hold or a frozen
figure - it issues a new version and books compensating ledger lines that cite
the original hold, so the job's totals are the frozen hold plus its
adjustments and the old invoice and its history remain.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Request

from . import audit as audit_mod, config, db, money, rbac, security
from .adapters import payment_escrow_adapter as escrow_adapter
from .models import (
    INVOICE_KINDS,
    conflict,
    forbidden,
    invoice_reply,
    not_found,
    read_json_object,
    require_fields,
    require_fixed,
    require_text,
    unprocessable,
)

router = APIRouter()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def fetch_invoice(conn, invoice_id: str):
    return conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()


def latest_invoice(conn, job_id: str):
    return conn.execute(
        "SELECT * FROM invoices WHERE job_id=? ORDER BY version DESC LIMIT 1", (job_id,)
    ).fetchone()


def _next_version(conn, job_id: str) -> int:
    row = conn.execute("SELECT MAX(version) AS v FROM invoices WHERE job_id=?", (job_id,)).fetchone()
    return int(row["v"] or 0) + 1


def create_invoice_row(conn, actor: dict | None, job, kind: str, totals: dict, *,
                       previous_invoice_id: str | None = None, reason: str | None = None,
                       status: str = "issued"):
    invoice_id = _new_id("inv")
    version = _next_version(conn, job["job_id"])
    now = config.now_iso()
    customer_profile_id = job["customer_profile_id"]
    contractor_profile_id = job["awarded_contractor_profile_id"]
    customer_name = rbac.profile_name(conn, customer_profile_id)
    contractor_name = rbac.profile_name(conn, contractor_profile_id)
    conn.execute(
        "INSERT INTO invoices(invoice_id, job_id, version, kind, status, agreed_price_aed, fee_aed, vat_aed, "
        "contractor_net_aed, currency, customer_profile_id, customer_name, contractor_profile_id, "
        "contractor_name, hold_id, previous_invoice_id, reason, rounding_rule, tax_inclusive, "
        "issued_at, issued_by_user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (invoice_id, job["job_id"], version, kind, status,
         f"{Decimal(str(totals['agreed_price_aed'])):.2f}", f"{Decimal(str(totals['fee_aed'])):.2f}",
         f"{Decimal(str(totals['vat_aed'])):.2f}", f"{Decimal(str(totals['contractor_net_aed'])):.2f}",
         totals["currency"], customer_profile_id, customer_name, contractor_profile_id, contractor_name,
         totals["hold_id"], previous_invoice_id, reason,
         totals["rounding_rule"], 1 if totals["tax_inclusive"] else 0, now,
         actor.get("user_id") if actor else None),
    )
    return fetch_invoice(conn, invoice_id)


def ensure_paid_invoice(conn, actor: dict | None, job, totals: dict):
    current = latest_invoice(conn, job["job_id"])
    if current is None:
        row = create_invoice_row(conn, actor, job, "completion", totals, status="paid")
        audit_mod.append(conn, actor, "invoice.generated", "invoice", row["invoice_id"], before=None,
                         after=invoice_reply(row))
        return row
    if current["status"] != "paid":
        conn.execute("UPDATE invoices SET status='paid' WHERE invoice_id=?", (current["invoice_id"],))
        audit_mod.append(conn, actor, "invoice.paid", "invoice", current["invoice_id"],
                         before={"status": current["status"]}, after={"status": "paid"})
        current = fetch_invoice(conn, current["invoice_id"])
    return current


def cancel_invoices_for_job(conn, actor: dict | None, job_id: str, reason: str) -> None:
    rows = conn.execute(
        "SELECT * FROM invoices WHERE job_id=? AND status IN ('issued','paid')", (job_id,)
    ).fetchall()
    for row in rows:
        conn.execute("UPDATE invoices SET status='cancelled' WHERE invoice_id=?", (row["invoice_id"],))
        audit_mod.append(conn, actor, "invoice.cancelled", "invoice", row["invoice_id"],
                         before={"status": row["status"]},
                         after={"status": "cancelled", "reason": reason})


def _job_for_invoice(conn, invoice):
    return conn.execute("SELECT * FROM jobs WHERE job_id=?", (invoice["job_id"],)).fetchone()


@router.post("/v1/jobs/{job_id}/invoices")
async def generate_invoice(job_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["kind"])
    kind = require_fixed(data.get("kind"), "kind", INVOICE_KINDS)
    with db.transaction() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        is_admin = rbac.is_admin(user)
        customer_profile = security.party_id(user, "customer")
        contractor_profile = security.party_id(user, "contractor")
        is_owner = bool(customer_profile and job["customer_profile_id"] == customer_profile)
        is_awarded_contractor = bool(contractor_profile
                                     and job["awarded_contractor_profile_id"] == contractor_profile)
        if not (is_admin or is_owner or is_awarded_contractor):
            raise forbidden("invoice is visible only to the job's customer, the awarded contractor or an admin")
        if is_admin and not (is_owner or is_awarded_contractor):
            rbac.audit_admin_override(conn, user, "job", job_id, "generate_invoice")
        totals = escrow_adapter.job_totals(conn, job)
        if totals is None or job["status"] == "open":
            raise conflict("an invoice can only be generated for an awarded job")
        if kind == "correction" and not is_admin:
            raise forbidden("only a platform admin may issue a correction invoice")
        if job["status"] == "paid" and kind in ("award", "completion"):
            # The paid invoice is immutable: the route returns the invoice already
            # issued for this job instead of issuing a new version.
            issued = latest_invoice(conn, job_id)
            if issued is not None:
                return invoice_reply(issued)
            raise conflict("the job is paid; its invoice is immutable, issue a correction instead")
        if kind == "completion" and job["status"] not in ("marked_done", "paid"):
            raise conflict("a completion invoice requires the job to be marked done")
        if kind == "cancelled":
            raise conflict("cannot generate an invoice for a cancelled job")
        if job["status"] == "cancelled":
            raise conflict("job is cancelled; no invoice can be generated")
        previous = latest_invoice(conn, job_id)
        if kind == "correction" and previous is None:
            raise conflict("no invoice exists to correct")
        row = create_invoice_row(conn, user, job, kind, totals,
                                 previous_invoice_id=previous["invoice_id"] if kind == "correction" and previous else None,
                                 reason=None)
        if kind == "correction" and previous is not None:
            conn.execute("UPDATE invoices SET status='superseded' WHERE invoice_id=?", (previous["invoice_id"],))
        audit_mod.append(conn, user, "invoice.generated", "invoice", row["invoice_id"], before=None,
                         after=invoice_reply(row))
        reply = invoice_reply(row)
    return reply


@router.get("/v1/jobs/{job_id}/invoice")
def read_job_invoice(job_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        row = latest_invoice(conn, job_id)
        if not row or not rbac.can_view_invoice(conn, user, row, job):
            raise not_found("invoice")
        rbac.audit_admin_override(conn, user, "invoice", row["invoice_id"], "read")
        reply = invoice_reply(row)
    return reply


@router.get("/v1/invoices")
def list_invoices(request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "invoice", "*", "list")
        rows = rbac.visible_invoices(conn, user)
    return [invoice_reply(row) for row in rows]


@router.get("/v1/invoices/{invoice_id}")
def read_invoice(invoice_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        row = fetch_invoice(conn, invoice_id)
        if not row:
            raise not_found("invoice")
        job = _job_for_invoice(conn, row)
        if not job or not rbac.can_view_invoice(conn, user, row, job):
            raise not_found("invoice")
        rbac.audit_admin_override(conn, user, "invoice", invoice_id, "read")
        reply = invoice_reply(row)
    return reply


@router.post("/v1/invoices/{invoice_id}/correct")
async def correct_invoice(invoice_id: str, request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    data = await read_json_object(request)
    require_fields(data, ["corrected_price_aed", "reason"])
    reason = require_text(data, "reason", max_len=1000)
    try:
        corrected = money.parse_money(data.get("corrected_price_aed"), "corrected_price_aed", positive=True)
    except money.MoneyError as exc:
        raise unprocessable(exc.field, exc.reason)
    with db.transaction() as conn:
        invoice = fetch_invoice(conn, invoice_id)
        if not invoice:
            raise not_found("invoice")
        if invoice["status"] == "superseded":
            raise conflict("this invoice version is superseded; correct the current invoice version")
        job = _job_for_invoice(conn, invoice)
        if not job:
            raise not_found("job")
        if job["status"] == "cancelled":
            raise conflict("job is cancelled; a cancelled invoice cannot be corrected")
        if invoice["status"] == "cancelled":
            raise conflict("invoice is cancelled and cannot be corrected")
        totals = escrow_adapter.job_totals(conn, job)
        if totals is None:
            raise conflict("no payment hold exists for this job")
        current_price = Decimal(str(invoice["agreed_price_aed"]))
        if corrected == current_price:
            raise unprocessable("corrected_price_aed", "must differ from the current agreed price")
        delta = money.round_fils(corrected - current_price)
        try:
            deltas = money.adjustment_deltas(delta, bool(invoice["tax_inclusive"]))
        except money.MoneyError as exc:
            raise unprocessable("corrected_price_aed", exc.reason)
        new_agreed = money.round_fils(corrected)
        new_fee = money.round_fils(Decimal(str(invoice["fee_aed"])) + deltas["adjustment_fee"])
        new_vat = money.round_fils(Decimal(str(invoice["vat_aed"])) + deltas["adjustment_vat"])
        new_net = money.round_fils(Decimal(str(invoice["contractor_net_aed"])) + deltas["adjustment_net"])
        # The product's own check of its figures: refuse and store nothing if it fails.
        if new_fee < 0 or new_vat < 0 or new_net < 0:
            raise conflict("the corrected figures would produce a negative fee, VAT or contractor net")
        held_total = money.round_fils(new_fee + new_net + new_vat)
        expected_total = new_agreed if invoice["tax_inclusive"] else money.round_fils(new_agreed + new_vat)
        if held_total != expected_total:
            raise conflict("internal totals check failed for the corrected invoice; nothing was stored")

        prev_snapshot = invoice_reply(invoice)
        conn.execute("UPDATE invoices SET status='superseded' WHERE invoice_id=?", (invoice_id,))
        new_totals = {
            "agreed_price_aed": new_agreed,
            "fee_aed": new_fee,
            "vat_aed": new_vat,
            "contractor_net_aed": new_net,
            "currency": totals["currency"],
            "hold_id": totals["hold_id"],
            "rounding_rule": totals["rounding_rule"],
            "tax_inclusive": totals["tax_inclusive"],
        }
        new_row = create_invoice_row(conn, user, job, "correction", new_totals,
                                     previous_invoice_id=invoice_id, reason=reason)
        adj = escrow_adapter.adjustment_lines(conn, user, job, totals["hold_id"], deltas)
        audit_mod.append(conn, user, "invoice.corrected", "invoice", new_row["invoice_id"],
                         before=prev_snapshot,
                         after={**invoice_reply(new_row), "reason": reason,
                                "previous_invoice_id": invoice_id,
                                "adjustment_entry_ids": adj["entry_ids"]})
        reply = {
            "invoice_id": new_row["invoice_id"],
            "previous_invoice_id": invoice_id,
            "job_id": job["job_id"],
            "version": new_row["version"],
            "status": new_row["status"],
            "hold_id": totals["hold_id"],
            "original_price_aed": float(current_price),
            "corrected_price_aed": float(corrected),
            "delta_price_aed": float(delta),
            "adjustment_fee_aed": float(deltas["adjustment_fee"]),
            "adjustment_vat_aed": float(deltas["adjustment_vat"]),
            "adjustment_net_aed": float(deltas["adjustment_net"]),
            "currency": totals["currency"],
            "issued_at": new_row["issued_at"],
        }
    return reply
