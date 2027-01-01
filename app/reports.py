"""The monthly list of hires as a spreadsheet: XLSX through document_writer, and a CSV written by the product.

Hires are counted in the month of the hand-out date, or of the booked from_date when the booking was called off before
hand-out. Only the latest corrected figures count; a cancelled hire is shown as cancelled. Every text cell is written
as text, so what a customer or staff member typed is never run as a formula by the program that opens the file.
"""

from __future__ import annotations

import calendar
import csv
import io
import uuid
from datetime import date

from fastapi import APIRouter, Header, Request

from factory_stamped.store_blocks import run as block_run

from . import clock, files, money, settlement, store, validators
from .errors import Conflict, Invalid

router = APIRouter()

HEADERS = [
    "Customer", "Tool number", "From", "To", "Status", "Hire charge", "Late days", "Late fee",
    "Late fee state", "Waived by", "Waiver reason", "Damage written", "Damage approved",
    "Deposit taken", "Deposit given back", "Shortfall owed", "GST", "Total including GST",
]
MONEY_COLUMNS = {5, 7, 11, 12, 13, 14, 15, 16, 17}
DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def _month_bounds(within: date) -> tuple[date, date]:
    first = date(within.year, within.month, 1)
    last_day = calendar.monthrange(within.year, within.month)[1]
    return first, date(within.year, within.month, last_day)


def _safe_text(value) -> str:
    text = "" if value is None else str(value)
    if text[:1] in DANGEROUS:
        return "'" + text
    return text


def _staff_names(shop_id: str) -> dict:
    return {row["user_id"]: row["name"] for row in store.get().read("staff", {"shop_id": shop_id})}


def _rows_for_month(shop_id: str, within: date) -> tuple[str, list[list], dict]:
    first, last = _month_bounds(within)
    database = store.get()
    bookings = database.read("bookings", {"shop_id": shop_id}, order="id")
    customers = {row["customer_id"]: row for row in database.read("customers", {"shop_id": shop_id})}
    tools = {row["tool_id"]: row for row in database.read("tools", {"shop_id": shop_id})}
    staff = _staff_names(shop_id)
    rows: list[list] = []
    totals = {"hire_charge": money.ZERO, "late_days": 0, "late_fee": money.ZERO, "damage_written": money.ZERO,
              "damage_approved": money.ZERO, "deposit_taken": money.ZERO, "deposit_returned": money.ZERO,
              "shortfall_owed": money.ZERO, "gst": money.ZERO, "total": money.ZERO}
    for booking in bookings:
        hand_day = clock.day_of(booking["handed_out_at"].isoformat()) if booking.get("handed_out_at") else None
        cancelled_before = booking["state"] == "cancelled" and hand_day is None
        counted_day = hand_day if hand_day is not None else (booking["from_date"] if cancelled_before else None)
        if counted_day is None or not (first <= counted_day <= last):
            continue
        charges = settlement.charges_of(database, shop_id, booking["booking_id"])
        written = sum((money.as_decimal(c["cost"]) for c in charges if c["state"] != "withdrawn"), money.ZERO)
        approved = settlement.approved_total(charges)
        deposit = settlement._deposit_row(database, shop_id, booking["booking_id"])
        taken = money.as_decimal(deposit["amount"]) if deposit else money.ZERO
        figures = settlement.compute_figures(booking, charges, taken)
        if booking["state"] == "cancelled":
            # a booking called off before hand out carries no charge: its deposit went back in full
            figures = dict(figures, hire_charge=money.ZERO, late_days=0, late_fee_charged=money.ZERO,
                           late_fee_gst=money.ZERO, damage_total=money.ZERO, damage_gst=money.ZERO,
                           total_gst=money.ZERO, deposit_taken=taken, deposit_applied=money.ZERO,
                           deposit_returned=taken, shortfall_owed=money.ZERO, total_price=money.ZERO)
            written = money.ZERO
            approved = money.ZERO
        late_fee_charged = figures["late_fee_charged"]
        customer = customers.get(booking["customer_id"], {})
        tool = tools.get(booking["tool_id"], {})
        waived_by_name = staff.get(booking.get("waived_by")) if booking.get("waived_by") else None
        rows.append([
            customer.get("name") or "",
            tool.get("number") or "",
            booking["from_date"].isoformat(),
            booking["to_date"].isoformat(),
            booking["state"],
            float(figures["hire_charge"]),
            int(figures["late_days"]),
            float(late_fee_charged),
            booking.get("late_fee_state") or "none",
            waived_by_name or "",
            booking.get("waiver_reason") or "",
            float(money.quantize(written)),
            float(approved),
            float(taken),
            float(figures["deposit_returned"]),
            float(figures["shortfall_owed"]),
            float(figures["total_gst"]),
            float(figures["total_price"]),
        ])
        totals["hire_charge"] += figures["hire_charge"]
        totals["late_days"] += int(figures["late_days"])
        totals["late_fee"] += late_fee_charged
        totals["damage_written"] += money.quantize(written)
        totals["damage_approved"] += approved
        totals["deposit_taken"] += taken
        totals["deposit_returned"] += figures["deposit_returned"]
        totals["shortfall_owed"] += figures["shortfall_owed"]
        totals["gst"] += figures["total_gst"]
        totals["total"] += figures["total_price"]
    return f"{first.year:04d}-{first.month:02d}", rows, totals


def _totals_row(totals: dict) -> list:
    return [
        "Totals", "", "", "", "", float(totals["hire_charge"]), int(totals["late_days"]), float(totals["late_fee"]),
        "", "", "", float(totals["damage_written"]), float(totals["damage_approved"]), float(totals["deposit_taken"]),
        float(totals["deposit_returned"]), float(totals["shortfall_owed"]), float(totals["gst"]), float(totals["total"]),
    ]


def _csv_bytes(rows: list[list], totals: list) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([_safe_text(h) for h in HEADERS])
    for row in rows:
        out = []
        for n, cell in enumerate(row):
            if n in MONEY_COLUMNS:
                out.append(f"{float(cell):.2f}")
            else:
                out.append(_safe_text(cell))
        writer.writerow(out)
    total_out = []
    for n, cell in enumerate(totals):
        if n in MONEY_COLUMNS:
            total_out.append(f"{float(cell):.2f}")
        else:
            total_out.append(_safe_text(cell))
    writer.writerow(total_out)
    return buffer.getvalue().encode("utf-8")


def build_report(shop_id: str, within: date) -> dict:
    month, rows, totals = _rows_for_month(shop_id, within)
    shop = store.get().read("shops", {"shop_id": shop_id}, limit=1)
    shop_name = shop[0]["name"] if shop else "the shop"
    totals_row = _totals_row(totals)
    table_rows = rows + [totals_row]
    content = [
        {"type": "heading", "text": f"Monthly list of hires, {month}", "level": 1},
        {"type": "paragraph", "text": f"Shop: {shop_name}. Days and times are the shop's own ({clock.timezone_name()}). "
                                        f"Hires are counted in the month of the hand-out day, or of the booked from date when the "
                                        f"booking was called off before hand-out. Money is in {money.currency()} with GST at "
                                        f"{(money.tax_rate() * 100).normalize():f}% shown apart."},
        {"type": "table", "title": "Hires", "headers": [str(h) for h in HEADERS], "rows": table_rows,
         "source": "hire records of the shop"},
        {"type": "paragraph", "text": "Money is recorded by HireDesk, not moved. Corrections count at their latest value only."},
    ]
    try:
        written = block_run("document_writer", input={
            "title": f"Monthly hires {month}", "format": "xlsx", "file_name": f"hires-{shop_id[:8]}-{month}",
            "content": content,
        })
    except Exception as exc:  # noqa: BLE001
        raise Conflict(f"the spreadsheet could not be written: {exc}") from None
    made = (written.get("files") or [{}])[0]
    import base64
    xlsx_bytes = base64.b64decode(made.get("content_base64") or "")
    csv_bytes = _csv_bytes(rows, totals_row)
    report_id = uuid.uuid4().hex
    xlsx_stored = files.store_bytes(shop_id, "report", report_id, f"hires-{month}.xlsx", xlsx_bytes, "system")
    csv_stored = files.store_bytes(shop_id, "report", report_id, f"hires-{month}.csv", csv_bytes, "system")
    return {
        "report_id": report_id,
        "month": month,
        "xlsx_file_id": xlsx_stored["file_id"],
        "csv_file_id": csv_stored["file_id"],
        "xlsx_sha256": xlsx_stored["sha256"],
        "csv_sha256": csv_stored["sha256"],
        "row_count": len(rows),
    }


@router.get("/api/reports/monthly")
async def get_monthly(request: Request, within_month: str | None = None, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    caller.require("reports.read")
    if within_month is None:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - no body, or not JSON
            body = {}
        if isinstance(body, dict):
            within_month = body.get("within_month")
    if within_month is None:
        raise Invalid("within_month is required", field="within_month")
    day = clock.parse_day(within_month, "within_month")
    return build_report(caller.shop_id, day)
