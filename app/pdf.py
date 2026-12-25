"""Adapter over document_writer: the invoice PDF.

The block writes the whole file from the form given: a title, headings, paragraphs, the hire
line table, figures each with its source (subtotal, GST shown apart, total, payments, credits,
balance), a CANCELLED or CREDITED mark where it applies and the plain notice that payment is
only recorded and no money is moved. Nothing is re-laid out by the product and nothing is cut
without a word.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from . import auth, config, db, money, scope, validation
from factory_stamped import store_blocks
from .errors import unavailable
from .payments import invoice_balance_summary
from .scope import Viewer
from .timeutil import parse_datetime, tz

router = APIRouter()

PAYMENT_NOTICE = "Payment is only recorded by Fleet101. No money is moved by this product."


def _f(value: Any) -> str:
    return format(money.q2(value), "f")


def _plain_amount(value: Any) -> str:
    return money.money_str(value)


def _currency_settings() -> tuple[str, str]:
    return money.currency(), money.country()


def build_invoice_pdf(tdb: db.TenantDB, invoice: dict[str, Any]) -> dict[str, Any]:
    invoice_id = int(invoice["id"])
    booking = tdb.get("bookings", int(invoice["booking_id"])) or {}
    machine = tdb.get("machines", int(invoice["machine_id"])) or {}
    renter = tdb.read("customer_contacts", {"user_id": invoice["renter_id"]}, limit=1)
    renter = renter[0] if renter else {}
    owner = scope.owner_contact(tdb) or {}
    profile = scope.business_profile(tdb) or {}
    currency, country_name = _currency_settings()
    figures = invoice_balance_summary(tdb, invoice)
    credits = tdb.read("credit_notes", {"invoice_id": invoice_id}, order="id")
    payments = tdb.read("payments", {"invoice_id": invoice_id}, order="id")
    refunds = tdb.read("refunds", {"invoice_id": invoice_id}, order="id")

    contacts_open = False
    if invoice.get("contract_id"):
        contract = tdb.get("contracts", int(invoice["contract_id"]))
        contacts_open = bool(contract and contract.get("accepted_version") is not None)

    seller_name = profile.get("company_name") or owner.get("name") or "Fleet101"
    seller_lines = [seller_name]
    if profile.get("abn"):
        seller_lines.append(f"ABN: {profile['abn']}")
    if contacts_open:
        seller_addr = profile.get("address") or owner.get("address") or ""
        if seller_addr:
            seller_lines.append(seller_addr)
        seller_contact = " ".join(x for x in [profile.get("email") or owner.get("email") or "", profile.get("phone") or owner.get("phone") or ""] if x)
        if seller_contact:
            seller_lines.append(seller_contact)
    else:
        seller_lines.append("(contact details open once the contract is accepted)")

    renter_name = renter.get("company_name") or renter.get("name") or "Renter"
    renter_lines = [renter_name]
    if contacts_open:
        for key in ("address", "email", "phone"):
            if renter.get(key):
                renter_lines.append(renter[key])
    else:
        renter_lines.append("(contact details open once the contract is accepted)")

    title = f"Tax Invoice {invoice['invoice_number']}"
    content: list[dict[str, Any]] = [
        {"type": "paragraph", "text": f"Issue date: {invoice['issue_date']}. Currency: {currency}. Country: {country_name}."},
        {"type": "heading", "text": "From", "level": 2},
        {"type": "paragraph", "text": ", ".join(seller_lines)},
        {"type": "heading", "text": "Bill to", "level": 2},
        {"type": "paragraph", "text": ", ".join(renter_lines)},
        {"type": "heading", "text": "Hire details", "level": 2},
        {
            "type": "table",
            "headers": ["Description", "Quantity", "Unit rate (" + currency + ")", "Amount (" + currency + ")"],
            "rows": [[
                invoice["line_description"], f"{float(invoice['line_quantity']):g}",
                _plain_amount(invoice["line_unit_rate"]), _plain_amount(invoice["hire_subtotal"]),
            ]],
            "title": "Hire line",
            "source": f"Invoice {invoice['invoice_number']}",
        },
        {"type": "paragraph", "text": f"Rate basis: {invoice['rate_basis']} ({invoice['rate_source']})."},
        {
            "type": "figures",
            "items": [
                {"name": "Hire subtotal", "value": _f(invoice["hire_subtotal"]), "unit": currency, "source": f"Invoice {invoice['invoice_number']}"},
                {"name": "GST", "value": _f(invoice["gst_amount"]), "unit": currency,
                 "source": f"GST at {float(money.tax_rate() * 100):g}% applied to the hire subtotal"},
                {"name": "Total", "value": _f(invoice["total_amount"]), "unit": currency, "source": f"Invoice {invoice['invoice_number']}"},
                {"name": "Payments recorded (net of refunds)", "value": _f(figures["net_paid"]), "unit": currency,
                 "source": "Recorded payments less recorded refunds"},
                {"name": "Credits", "value": _f(figures["credits_total"]), "unit": currency,
                 "source": "Credit notes linked to this invoice"},
                {"name": "Balance", "value": _f(figures["balance"]), "unit": currency, "source": "Total less payments (net) and credits"},
            ],
        },
    ]
    if payments:
        content.append({
            "type": "table",
            "headers": ["Payment date", "Method", "Reference", "Amount (" + currency + ")"],
            "rows": [[p["payment_date"], p["method"], p["reference"], _plain_amount(p["amount"])] for p in payments],
            "title": "Payments recorded",
            "source": f"Invoice {invoice['invoice_number']}",
        })
    if refunds:
        content.append({
            "type": "table",
            "headers": ["Refund date", "Method", "Reference", "Amount (" + currency + ")"],
            "rows": [[r["refund_date"], r["method"], r["reference"], _plain_amount(r["amount"])] for r in refunds],
            "title": "Refunds recorded",
            "source": f"Invoice {invoice['invoice_number']}",
        })
    if credits:
        content.append({
            "type": "table",
            "headers": ["Credit note", "Subtotal (" + currency + ")", "GST (" + currency + ")", "Total (" + currency + ")"],
            "rows": [[c["credit_number"], _plain_amount(c["subtotal"]), _plain_amount(c["gst_amount"]), _plain_amount(c["total_amount"])] for c in credits],
            "title": "Credit notes linked to this invoice",
            "source": f"Invoice {invoice['invoice_number']}",
        })
    if invoice["status"] == "cancelled":
        content.append({"type": "heading", "text": "CANCELLED", "level": 1})
        reason = invoice.get("cancel_reason") or "Invoice cancelled"
        content.append({"type": "paragraph", "text": f"This invoice was cancelled. Reason: {reason}."})
        if credits:
            names = ", ".join(c["credit_number"] for c in credits)
            content.append({"type": "paragraph", "text": f"Linked credit note(s): {names}. The original invoice and its credit note stay linked."})
    elif credits or figures["status"] == "credited":
        content.append({"type": "heading", "text": "CREDITED", "level": 1})
        content.append({"type": "paragraph", "text": "This invoice has linked credit note(s) shown above; the credit keeps its link to the original invoice."})
    content.append({"type": "paragraph", "text": "Balance is total less recorded payments (net of refunds) and credits. A negative balance is owed back to the renter."})
    content.append({"type": "paragraph", "text": PAYMENT_NOTICE})

    try:
        out = store_blocks.run("document_writer", input={
            "title": title, "content": content, "format": "pdf",
            "file_name": f"invoice-{invoice['invoice_number']}",
        })
    except Exception as exc:
        out = {"status": "error", "error": str(exc)}
    if not isinstance(out, dict) or out.get("status") != "success":
        reason = (out or {}).get("error") if isinstance(out, dict) else "no answer"
        raise unavailable(f"the invoice PDF could not be written: {reason}")
    files = out.get("files") or []
    if not files:
        raise unavailable("the invoice PDF could not be written: the document block returned no file")
    f = files[0]
    return {
        "file_name": f.get("file_name"), "mime_type": f.get("mime_type"), "size": f.get("size"),
        "sha256": f.get("sha256"), "content_base64": f.get("content_base64"),
    }


@router.get("/invoices/{id}/pdf")
def invoice_pdf(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    invoice_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "invoices.read")
    tdb = db.tenant_db(viewer.tenant_id)
    invoice = scope.require_invoice_view(tdb, viewer, invoice_id)
    out = build_invoice_pdf(tdb, invoice)
    from .audit_adapter import log as audit_log

    audit_log(viewer.tenant_id, viewer.user_id, "invoice.pdf_read", resource_type="invoice", resource_id=invoice_id,
              details={"file_name": out["file_name"], "sha256": out["sha256"]})
    return out
