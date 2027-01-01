"""Hire agreement and return receipt PDFs, built through the document_writer block from the records as they stand.

Each document is stored as issued with its sha256 and version; a corrected document supersedes the older versions,
which stay stored. GST stands as its own line, and the page says in plain words that money is recorded, not moved.
"""

from __future__ import annotations

import base64
import uuid

from fastapi import APIRouter, Header
from fastapi.responses import Response

from factory_stamped.store_blocks import run as block_run

from . import clock, files, money, store
from .errors import Conflict, Invalid, NotFound

router = APIRouter()

DOCUMENT_TYPES = ("agreement", "return_receipt", "corrected_agreement", "corrected_return_receipt")
FAMILY = {
    "agreement": "agreement",
    "corrected_agreement": "agreement",
    "return_receipt": "receipt",
    "corrected_return_receipt": "receipt",
}
TITLES = {
    "agreement": "Hire Agreement",
    "return_receipt": "Return Receipt",
    "corrected_agreement": "Corrected Hire Agreement",
    "corrected_return_receipt": "Corrected Return Receipt",
}


def _one(table: str, where: dict) -> dict | None:
    rows = store.get().read(table, where, limit=1)
    return rows[0] if rows else None


def _context(shop_id: str, booking: dict) -> dict:
    return {
        "shop": _one("shops", {"shop_id": shop_id}) or {},
        "customer": _one("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}) or {},
        "tool": _one("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}) or {},
        "deposit": _one("deposits", {"shop_id": shop_id, "booking_id": booking["booking_id"]}),
        "settlement": _one("settlements", {"shop_id": shop_id, "booking_id": booking["booking_id"]}),
        "charges": store.get().read("damage_charges", {"shop_id": shop_id, "booking_id": booking["booking_id"]}, order="id"),
    }


def _approved_charges(charges: list[dict]) -> list[dict]:
    return [c for c in charges if c["state"] in ("approved", "charged")]


def build_content(shop_id: str, booking: dict, document_type: str, note: str | None = None) -> list[dict]:
    """The document form: title rows, the hire, the conditions and the money with GST as its own line."""
    ctx = _context(shop_id, booking)
    shop, customer, tool = ctx["shop"], ctx["customer"], ctx["tool"]
    cur = money.currency()
    rate = money.tax_rate()
    percent = f"{(rate * 100).normalize():f}%"
    days = (booking["to_date"] - booking["from_date"]).days + 1
    deposit_taken = money.text(ctx["deposit"]["amount"]) if ctx["deposit"] else "not taken"
    parts: list[dict] = []
    if note:
        parts.append({"type": "paragraph", "text": note})
    if booking["state"] == "cancelled":
        parts.append({"type": "heading", "text": "CANCELLED", "level": 1})
        parts.append({"type": "paragraph", "text": "This booking was called off before the tool was handed out."})

    parts.append({"type": "table", "title": "Hire", "headers": ["Item", "Detail"], "source": "hire record", "rows": [
        ["Shop", shop.get("name") or ""],
        ["Customer", customer.get("name") or ""],
        ["Customer phone", customer.get("phone") or ""],
        ["Tool number", tool.get("number") or ""],
        ["Hire from", booking["from_date"].isoformat()],
        ["Hire to", booking["to_date"].isoformat()],
        ["Days", f"{days}"],
        ["Daily price", f"{cur} {money.text(booking['daily_price'])}"],
        ["Deposit on this hire", f"{cur} {money.text(booking['deposit'])}"],
        ["Deposit taken", deposit_taken if deposit_taken == "not taken" else f"{cur} {deposit_taken}"],
        ["Hire status", booking["state"]],
    ]})

    condition_rows = [["Condition at hand out", booking.get("hand_out_condition") or "not recorded yet"]]
    hand_photos = booking.get("hand_out_photo_ids") or []
    condition_rows.append(["Photos at hand out", ", ".join(hand_photos) if hand_photos else "none"])
    if booking.get("returned_on"):
        condition_rows.append(["Condition at return", booking.get("return_condition") or ""])
        return_photos = booking.get("return_photo_ids") or []
        condition_rows.append(["Photos at return", ", ".join(return_photos) if return_photos else "none"])
        condition_rows.append(["Returned on", booking["returned_on"].isoformat()])
    parts.append({"type": "table", "title": "Condition", "headers": ["Item", "Detail"],
                  "source": "hire record", "rows": condition_rows})

    settlement = ctx["settlement"]
    hire_gst = money.gst_of(booking["hire_charge"])
    late_fee = booking.get("late_fee_amount") or money.ZERO
    late_fee_charged = money.ZERO if booking.get("late_fee_state") == "waived" else late_fee
    late_gst = money.gst_of(late_fee_charged)
    approved = _approved_charges(ctx["charges"])
    damage_total = sum((money.as_decimal(c["approved_cost"] if c.get("approved_cost") is not None else c["cost"]) for c in approved), money.ZERO)
    damage_gst = money.gst_of(damage_total)
    total_gst = hire_gst + late_gst + damage_gst
    total_price = booking["hire_charge"] + late_fee_charged + damage_total + total_gst
    money_rows = [
        ["Hire charge", f"{cur} {money.text(booking['hire_charge'])}"],
        [f"GST on hire charge ({percent})", f"{cur} {money.text(hire_gst)}"],
    ]
    if document_type in ("return_receipt", "corrected_return_receipt") or booking["state"] in ("returned", "closed"):
        late_days = int(booking.get("late_days") or 0)
        money_rows.append([f"Late days ({late_days} days at {money.text(booking['daily_price'])})", f"{cur} {money.text(late_fee)}"])
        if booking.get("late_fee_state") == "waived":
            money_rows.append(["Late fee waived", "yes, at no charge"])
        money_rows.append([f"GST on late fee ({percent})", f"{cur} {money.text(late_gst)}"])
        money_rows.append(["Approved damage", f"{cur} {money.text(damage_total)}"])
        money_rows.append([f"GST on approved damage ({percent})", f"{cur} {money.text(damage_gst)}"])
    money_rows.append(["Total GST (held apart for the government)", f"{cur} {money.text(total_gst)}"])
    money_rows.append(["Total price including GST", f"{cur} {money.text(total_price)}"])
    if settlement or booking["state"] == "closed":
        money_rows.append(["Deposit taken", f"{cur} {money.text(ctx['deposit']['amount'] if ctx['deposit'] else money.ZERO)}"])
        money_rows.append(["Deposit applied to charges", f"{cur} {money.text(settlement['deposit_applied'] if settlement else booking.get('deposit_applied'))}"])
        money_rows.append(["Deposit given back", f"{cur} {money.text(settlement['deposit_returned'] if settlement else booking.get('deposit_returned'))}"])
        money_rows.append(["Shortfall owed by the customer", f"{cur} {money.text(settlement['shortfall_owed'] if settlement else booking.get('shortfall_owed'))}"])
    parts.append({"type": "table", "title": "Money", "headers": ["Line", "Amount"], "source": "hire record", "rows": money_rows})

    if approved:
        charge_rows = [[c["description"], f"{cur} {money.text(c.get('approved_cost') if c.get('approved_cost') is not None else c['cost'])}",
                        c.get("photo_file_id") or "", c["state"]] for c in approved]
        parts.append({"type": "table", "title": "Approved damage", "headers": ["Damage", "Approved cost", "Photo", "State"],
                      "source": "damage charges", "rows": charge_rows})

    parts.append({"type": "paragraph",
                  "text": "Money is recorded by HireDesk, not moved: this document records the deposit and the charges of the hire."})
    parts.append({"type": "paragraph", "text": f"Issued {clock.now().isoformat(timespec='seconds')} by HireDesk."})
    return parts


def _family_docs(shop_id: str, booking_id: str, family: str) -> list[dict]:
    rows = store.get().read("documents", {"shop_id": shop_id, "booking_id": booking_id}, order="id")
    return [row for row in rows if FAMILY.get(row["document_type"]) == family]


def issue(shop_id: str, booking: dict, document_type: str, created_by: str, *,
          correction_id: str | None = None, corrections_text: str | None = None) -> dict:
    """Write the PDF from the records as they stand, keep it as issued, and supersede the older versions."""
    family = FAMILY[document_type]
    earlier = _family_docs(shop_id, booking["booking_id"], family)
    version = len(earlier) + 1
    note = None
    if document_type.startswith("corrected"):
        if not corrections_text:
            raise Conflict("a corrected document needs a correction first")
        note = f"Corrected on {clock.now().isoformat(timespec='seconds')}. This document replaces the earlier version. What was corrected: {corrections_text}."
    content = build_content(shop_id, booking, document_type, note=note)
    title = TITLES[document_type]
    name = f"{title.replace(' ', '-')}-{(booking.get('_tool_number') or booking['tool_id'])[:24]}-v{version}"
    try:
        written = block_run("document_writer", input={
            "title": title, "format": "pdf", "file_name": name, "content": content,
        })
    except Exception as exc:  # noqa: BLE001
        raise Conflict(f"the document could not be written: {exc}") from None
    made = (written.get("files") or [{}])[0]
    raw = base64.b64decode(made.get("content_base64") or "")
    document_id = uuid.uuid4().hex
    stored = files.store_bytes(shop_id, "document", document_id, made.get("file_name") or f"{name}.pdf", raw, created_by)
    row = {
        "document_id": document_id,
        "shop_id": shop_id,
        "booking_id": booking["booking_id"],
        "document_type": document_type,
        "version": version,
        "file_id": stored["file_id"],
        "file_name": stored["filename"],
        "sha256": stored["sha256"],
        "size": stored["size"],
        "superseded": False,
        "cancelled": booking.get("state") == "cancelled" and family == "agreement",
        "created_by": created_by,
        "created_at": clock.now(),
        "correction_id": correction_id,
    }
    database = store.get()
    database.insert("documents", row)
    for old in earlier:
        if not old.get("superseded"):
            database.update("documents", {"superseded": True}, {"document_id": old["document_id"], "shop_id": shop_id})
    link = "agreement_document_id" if family == "agreement" else "receipt_document_id"
    database.update("bookings", {link: document_id}, {"booking_id": booking["booking_id"], "shop_id": shop_id})
    return row


def mark_agreement_cancelled(shop_id: str, booking_id: str) -> None:
    """A hire that was called off has its agreement marked cancelled."""
    database = store.get()
    for row in _family_docs(shop_id, booking_id, "agreement"):
        if not row.get("cancelled"):
            database.update("documents", {"cancelled": True}, {"document_id": row["document_id"], "shop_id": shop_id})


def reply(row: dict) -> dict:
    return {
        "document_id": row["document_id"],
        "booking_id": row.get("booking_id"),
        "document_type": row["document_type"],
        "version": row["version"],
        "file_name": row["file_name"],
        "sha256": row["sha256"],
        "size": row["size"],
    }


def _caller(authorization: str | None):
    from . import deps
    return deps.caller_from_header(authorization)


@router.post("/api/bookings/{booking_id}/documents")
async def post_document(booking_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    caller.require("documents.issue" if caller.may("documents.issue") else "bookings.write", "your role may not issue documents")
    from . import validators, booking_rules
    data = validators.as_object(body)
    document_type = validators.req_choice(data, "document_type", DOCUMENT_TYPES)
    booking = booking_rules.get_booking(caller.shop_id, booking_id)
    if document_type in ("corrected_agreement", "corrected_return_receipt"):
        corrections = store.get().read("corrections", {"shop_id": caller.shop_id, "booking_id": booking_id}, order="id")
        if not corrections:
            raise Conflict("a corrected document needs a correction on this hire first")
    if document_type in ("return_receipt", "corrected_return_receipt") and booking["state"] == "booked":
        raise Conflict("a return receipt is written when the tool has been handed out")
    tool = store.get().read("tools", {"shop_id": caller.shop_id, "tool_id": booking["tool_id"]}, limit=1)
    booking = dict(booking)
    booking["_tool_number"] = tool[0]["number"] if tool else booking["tool_id"]
    corrections_text = None
    correction_id = None
    if document_type.startswith("corrected"):
        corrections = store.get().read("corrections", {"shop_id": caller.shop_id, "booking_id": booking_id}, order="id")
        last = corrections[-1]
        correction_id = last["correction_id"]
        corrections_text = f"{last['field_name']} was put right from {last['old_value']} to {last['new_value']} ({last['reason']})"
    row = issue(caller.shop_id, booking, document_type, caller.user_id,
                correction_id=correction_id, corrections_text=corrections_text)
    from . import audit
    audit.record(caller.shop_id, caller.user_id, "document.issued", resource_type="document",
                 resource_id=row["document_id"], details={"booking_id": booking_id, "document_type": document_type, "version": row["version"]})
    return reply(row)


@router.get("/api/documents/{document_id}")
async def get_document(document_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    rows = store.get().read("documents", {"shop_id": caller.shop_id, "document_id": document_id}, limit=1)
    if not rows:
        raise NotFound("there is no such document here")
    row = rows[0]
    file_row = store.get().read("files", {"shop_id": caller.shop_id, "file_id": row["file_id"]}, limit=1)
    if not file_row:
        raise NotFound("the stored file of this document is gone")
    _, raw = files.fetch(caller.shop_id, row["file_id"])
    return Response(content=raw, media_type="application/pdf", headers={
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename=\"{row['file_name']}\"",
        "Content-Length": str(len(raw)),
        "Cache-Control": "no-store",
    })
