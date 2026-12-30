"""Adapter over the document_writer Store block.

Builds agreement, receipt, monthly and export documents from stored rows and
photos.  Only uploads whose detected kind is a safe raster image are embedded
in PDFs and XLSX; every other stored file is listed by its stored name and
never embedded, and document building never fails because a stored upload is
not an image.  Stored bytes carry sha256; superseded versions are kept and
only the latest is current.
"""

from __future__ import annotations

import base64
import io
import threading

from factory_stamped.store_blocks import run

from app import clock, db as db_mod, files_store, money, uploads

_LOCK = threading.Lock()

DOC_TYPES = ("agreement", "receipt", "monthly_report", "export")
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class DocumentError(Exception):
    pass


def _num(value) -> float:
    return float(money.dec(value))


def _run_writer(payload: dict) -> tuple[bytes, str, str, str]:
    try:
        result = run("document_writer", input=payload)
    except Exception as exc:  # noqa: BLE001
        raise DocumentError(f"document_writer refused: {exc}") from exc
    files = result.get("files") if isinstance(result, dict) else None
    if not files or not isinstance(files, list):
        raise DocumentError("document_writer returned no file")
    one = files[0]
    try:
        raw = base64.b64decode(one["content_base64"])
    except Exception as exc:  # noqa: BLE001
        raise DocumentError("document_writer returned no readable bytes") from exc
    name = str(one.get("file_name") or payload.get("file_name") or "document")
    mime = str(one.get("mime_type") or CONTENT_TYPES.get(str(payload.get("format")), "application/octet-stream"))
    digest = str(one.get("sha256") or uploads.sha256_hex(raw))
    return raw, name, mime, digest


def _embed_images(raw: bytes, fmt: str, images: list[tuple[str, bytes]]) -> bytes:
    """Embed only safe raster images; never fail the document because an image could not be added."""
    if not images:
        return raw
    if fmt == "pdf":
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(stream=raw, filetype="pdf")
            for name, blob in images:
                try:
                    page = doc.new_page(width=595, height=842)
                    page.insert_text((50, 50), name[:100])
                    page.insert_image(fitz.Rect(50, 70, 545, 760), stream=blob, keep_proportion=True)
                except Exception:  # noqa: BLE001 - skip this image only
                    continue
            return doc.tobytes()
        except Exception:  # noqa: BLE001 - the document still stands without the picture
            return raw
    if fmt == "xlsx":
        try:
            from openpyxl import load_workbook
            from openpyxl.drawing.image import Image as XLImage

            wb = load_workbook(io.BytesIO(raw))
            sheet = wb.create_sheet("Photos")
            anchor_row = 1
            for name, blob in images:
                try:
                    sheet.cell(row=anchor_row, column=1, value=name[:200])
                    picture = XLImage(io.BytesIO(blob))
                    picture.width = min(picture.width or 320, 320)
                    picture.height = min(picture.height or 240, 240)
                    sheet.add_image(picture, f"A{anchor_row + 1}")
                    anchor_row += 18
                except Exception:  # noqa: BLE001 - skip this image only
                    anchor_row += 2
            out = io.BytesIO()
            wb.save(out)
            return out.getvalue()
        except Exception:  # noqa: BLE001
            return raw
    return raw


def _photo_table(shop_id: str, photos: list[dict]) -> tuple[list[list], list[tuple[str, bytes]]]:
    """A table listing every stored upload by its stored name; safe images also embedded."""
    rows: list[list] = []
    images: list[tuple[str, bytes]] = []
    for photo in photos:
        name = photo.get("filename") or photo.get("file_id") or "file"
        kind = photo.get("kind") or "binary"
        is_image = bool(photo.get("is_image"))
        shown = "embedded (safe image)" if is_image else "listed only (not an image)"
        rows.append([name, kind, shown])
        if is_image and photo.get("file_id"):
            found = files_store.retrieve_bytes(shop_id, photo["file_id"])
            if found is not None:
                raw, _ = found
                if uploads.detect_kind(raw)[2]:
                    images.append((name, raw))
    return rows, images


def _supersede_and_insert(
    db,
    *,
    shop_id: str,
    doc_type: str,
    format_name: str,
    file_id: str,
    file_name: str,
    content_type: str,
    sha256: str,
    size: int,
    issued_by: str,
    hire_id: str | None = None,
    month: str | None = None,
) -> dict:
    where = {"shop_id": shop_id, "doc_type": doc_type}
    if hire_id is not None:
        where["hire_id"] = hire_id
    if month is not None:
        where["month"] = month
    with _LOCK:
        existing = db.read("documents", where, order="id")
        now = clock.now_utc()
        for old in existing:
            if old.get("status") == "current":
                db.update("documents", {"status": "superseded", "superseded_at": now}, {"shop_id": shop_id, "document_id": old["document_id"]})
        version = len(existing) + 1
        document_id = db_mod.new_id("doc")
        row = {
            "document_id": document_id,
            "shop_id": shop_id,
            "hire_id": hire_id,
            "doc_type": doc_type,
            "format": format_name,
            "month": month,
            "version": version,
            "status": "current",
            "file_id": file_id,
            "file_name": file_name,
            "content_type": content_type,
            "sha256": sha256,
            "size": size,
            "issued_by": issued_by,
            "issued_at": now,
            "superseded_at": None,
        }
        db.insert("documents", row)
        return row


def create_document(
    db,
    *,
    shop_id: str,
    doc_type: str,
    payload: dict,
    issued_by: str,
    hire_id: str | None = None,
    month: str | None = None,
    images: list[tuple[str, bytes]] | None = None,
) -> dict:
    fmt = str(payload.get("format") or "pdf")
    raw, file_name, mime, digest = _run_writer(payload)
    raw = _embed_images(raw, fmt, images or [])
    digest = uploads.sha256_hex(raw)
    stored = files_store.store_bytes(shop_id, raw, file_name, metadata={"document": doc_type})
    return _supersede_and_insert(
        db,
        shop_id=shop_id,
        doc_type=doc_type,
        format_name=fmt,
        file_id=stored["file_id"],
        file_name=stored["filename"],
        content_type=mime or CONTENT_TYPES.get(fmt, "application/octet-stream"),
        sha256=digest,
        size=len(raw),
        issued_by=issued_by,
        hire_id=hire_id,
        month=month,
    )


def _issued_line(row: dict) -> str:
    return f"{row.get('name', '')} at {clock.now().isoformat(timespec='seconds')}"


def agreement_payload(db, shop_id: str, hire_id: str, issued_by: str, issued_by_name: str) -> tuple[dict, list[tuple[str, bytes]]]:
    snapshot = db_mod.hire_snapshot(db, shop_id, hire_id)
    if snapshot is None:
        raise DocumentError("hire not found")
    hire, effective, figures = snapshot["hire"], snapshot["effective"], snapshot["figures"]
    shop = db_mod.one(db, "shops", {"shop_id": shop_id}) or {}
    customer = db_mod.one(db, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
    tool = db_mod.one(db, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
    photos = db.read("hire_photos", {"shop_id": shop_id, "hire_id": hire_id, "phase": "handout"}, order="id")
    photo_rows, images = _photo_table(shop_id, photos)
    currency = hire.get("currency") or money.currency()
    rate = (money.tax_rate() * 100).quantize(money.TWO)
    details_rows = [
        ["Shop", shop.get("name") or ""],
        ["Hire reference", hire.get("reference") or ""],
        ["Customer", customer.get("name") or ""],
        ["Phone", customer.get("phone") or ""],
        ["Tool number", tool.get("number") or ""],
        ["Daily price", f"{money.fmt(effective['daily_price'])} {currency}"],
        ["Deposit recorded", f"{money.fmt(effective['deposit_taken_amount'])} {currency}"],
        ["Handed out on", effective["hand_out_date"].isoformat() if effective["hand_out_date"] else ""],
        ["Due back", effective["due_date"].isoformat() if effective["due_date"] else ""],
        ["Hire days", str(figures["hire_days"])],
        ["Hand-out condition", effective.get("hand_out_condition") or ""],
        ["Issued by", issued_by_name or issued_by],
    ]
    content = [
        {"type": "heading", "text": "Hire details", "level": 2},
        {"type": "table", "headers": ["Item", "Value"], "rows": details_rows},
        {"type": "heading", "text": "VAT and deposit treatment", "level": 2},
        {
            "type": "paragraph",
            "text": (
                f"VAT at {rate}% applies to the hire charge of the booked days and to any late fee. "
                "The deposit is recorded and is not taxed. HireDesk records deposits and does not hold or move money."
            ),
        },
        {"type": "heading", "text": "Hand-out condition photos", "level": 2},
    ]
    if photo_rows:
        content.append({"type": "table", "headers": ["Stored file", "Kind", "Treatment"], "rows": photo_rows})
    else:
        content.append({"type": "paragraph", "text": "No hand-out photo was stored."})
    content.append(
        {
            "type": "paragraph",
            "text": "Only uploads detected as safe raster images are embedded; every other stored file is listed by its stored name only.",
        }
    )
    payload = {
        "title": f"Hire Agreement {hire.get('reference') or hire_id}",
        "content": content,
        "format": "pdf",
        "file_name": f"agreement-{hire.get('reference') or hire_id}",
        "direction": "ltr",
    }
    return payload, images


def receipt_payload(db, shop_id: str, hire_id: str, issued_by: str, issued_by_name: str) -> tuple[dict, list[tuple[str, bytes]]]:
    snapshot = db_mod.hire_snapshot(db, shop_id, hire_id)
    if snapshot is None:
        raise DocumentError("hire not found")
    hire, effective, figures = snapshot["hire"], snapshot["effective"], snapshot["figures"]
    shop = db_mod.one(db, "shops", {"shop_id": shop_id}) or {}
    customer = db_mod.one(db, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
    tool = db_mod.one(db, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
    currency = hire.get("currency") or money.currency()
    rate = (money.tax_rate() * 100).quantize(money.TWO)
    photos = db.read("hire_photos", {"shop_id": shop_id, "hire_id": hire_id, "phase": "return"}, order="id")
    photo_rows, images = _photo_table(shop_id, photos)
    approved = [d for d in snapshot["damages"] if d.get("status") == "approved"]
    charges_rows = [
        ["Hire charge", money.fmt(figures["hire_net"]), money.fmt(figures["hire_vat"]), money.fmt(figures["hire_total"])],
        [
            "Late fee",
            money.fmt(figures["late_fee_net"]),
            money.fmt(figures["late_fee_vat"]),
            money.fmt(figures["late_fee_total"]),
        ],
        ["Waived late fee", "0.00", "0.00", f"-{money.fmt(figures['waived_amount'])}"],
    ]
    for d in approved:
        charges_rows.append([f"Damage: {d.get('description') or ''}", money.fmt(d.get("cost_aed")), "0.00", money.fmt(d.get("cost_aed"))])
    details = [
        ["Shop", shop.get("name") or ""],
        ["Hire reference", hire.get("reference") or ""],
        ["Customer", customer.get("name") or ""],
        ["Tool number", tool.get("number") or ""],
        ["Handed out on", effective["hand_out_date"].isoformat() if effective["hand_out_date"] else ""],
        ["Due back", effective["due_date"].isoformat() if effective["due_date"] else ""],
        ["Returned on", effective["return_date"].isoformat() if effective.get("return_date") else ""],
        ["Late days", str(figures["late_days"])],
        ["Return condition", effective.get("return_condition") or ""],
        ["Issued by", issued_by_name or issued_by],
    ]
    totals_rows = [
        ["Total charges", money.fmt(figures["total_charges"])],
        ["Deposit taken", money.fmt(figures["deposit_taken_amount"])],
        ["Deposit returned", money.fmt(figures["deposit_refunded_amount"])],
        ["Amount owed", money.fmt(figures["owed_amount"])],
    ]
    content = [
        {"type": "heading", "text": "Hire and return", "level": 2},
        {"type": "table", "headers": ["Item", "Value"], "rows": details},
        {"type": "heading", "text": "Charges with VAT shown apart", "level": 2},
        {"type": "table", "headers": ["Charge", "Net", "VAT", "Total"], "rows": charges_rows},
        {"type": "heading", "text": "Deposit and amount owed", "level": 2},
        {"type": "table", "headers": ["Item", f"Amount ({currency})"], "rows": totals_rows},
        {
            "type": "paragraph",
            "text": (
                f"VAT at {rate}% is shown apart on the hire charge and the late fee; the deposit is not taxed. "
                "HireDesk records deposits and repayments and does not hold or move money."
            ),
        },
        {"type": "heading", "text": "Return condition photos", "level": 2},
    ]
    if photo_rows:
        content.append({"type": "table", "headers": ["Stored file", "Kind", "Treatment"], "rows": photo_rows})
    else:
        content.append({"type": "paragraph", "text": "No return condition photo was stored."})
    content.append(
        {
            "type": "paragraph",
            "text": "Only uploads detected as safe raster images are embedded; every other stored file is listed by its stored name only.",
        }
    )
    payload = {
        "title": f"Return Receipt {hire.get('reference') or hire_id}",
        "content": content,
        "format": "pdf",
        "file_name": f"receipt-{hire.get('reference') or hire_id}",
        "direction": "ltr",
    }
    return payload, images


def issue_agreement(db, shop_id: str, hire_id: str, issued_by: str, issued_by_name: str) -> dict:
    payload, images = agreement_payload(db, shop_id, hire_id, issued_by, issued_by_name)
    return create_document(db, shop_id=shop_id, doc_type="agreement", payload=payload, issued_by=issued_by, hire_id=hire_id, images=images)


def issue_receipt(db, shop_id: str, hire_id: str, issued_by: str, issued_by_name: str) -> dict:
    payload, images = receipt_payload(db, shop_id, hire_id, issued_by, issued_by_name)
    return create_document(db, shop_id=shop_id, doc_type="receipt", payload=payload, issued_by=issued_by, hire_id=hire_id, images=images)


def monthly_rows(db, shop_id: str, month: str) -> tuple[list[str], list[list]]:
    """Every hire of the shop whose effective hand-out date falls in the month."""
    headers = [
        "Hire reference",
        "Tool",
        "Customer",
        "Booked days",
        "Hand-out date",
        "Due date",
        "Return date",
        "Late days",
        "Hire net",
        "Hire VAT",
        "Late fee net",
        "Late fee VAT",
        "Waived",
        "Approved damage",
        "Total charges",
        "Deposit taken",
        "Deposit returned",
        "Amount owed",
        "Currency",
    ]
    hires = db.read("hires", {"shop_id": shop_id}, order="id")
    out: list[list] = []
    for hire in hires:
        snapshot = db_mod.hire_snapshot(db, shop_id, hire["hire_id"])
        if snapshot is None:
            continue
        effective, figures = snapshot["effective"], snapshot["figures"]
        hand_out = effective.get("hand_out_date")
        if hand_out is None or hand_out.strftime("%Y-%m") != month:
            continue
        customer = db_mod.one(db, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
        tool = db_mod.one(db, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
        currency = hire.get("currency") or money.currency()
        out.append(
            [
                hire.get("reference") or "",
                tool.get("number") or "",
                customer.get("name") or "",
                int(figures["hire_days"]),
                hand_out.isoformat(),
                effective["due_date"].isoformat() if effective.get("due_date") else "",
                effective["return_date"].isoformat() if effective.get("return_date") else "",
                int(figures["late_days"]),
                _num(figures["hire_net"]),
                _num(figures["hire_vat"]),
                _num(figures["late_fee_net"]),
                _num(figures["late_fee_vat"]),
                _num(figures["waived_amount"]),
                _num(figures["damage_total"]),
                _num(figures["total_charges"]),
                _num(figures["deposit_taken_amount"]),
                _num(figures["deposit_refunded_amount"]),
                _num(figures["owed_amount"]),
                currency,
            ]
        )
    out.sort(key=lambda r: (str(r[4]), str(r[0])))
    return headers, out


def monthly_document(db, shop_id: str, month: str, fmt: str, issued_by: str, issued_by_name: str) -> dict:
    headers, rows = monthly_rows(db, shop_id, month)
    if fmt == "xlsx":
        # Never let what a user typed be run as a formula by the spreadsheet program.
        def safe(cell):
            if isinstance(cell, str) and cell and cell[0] in ("=", "+", "-", "@", "\t", "\r"):
                return "'" + cell
            return cell

        headers = [safe(h) for h in headers]
        rows = [[safe(c) for c in row] for row in rows]
    content: list[dict] = []
    if rows:
        content.append({"type": "table", "headers": headers, "rows": rows, "title": f"Hires for {month}"})
    else:
        content.append({"type": "paragraph", "text": f"No hires were recorded in {month}."})
    content.append(
        {
            "type": "paragraph",
            "text": "VAT is shown apart on hire and late fees only; the deposit is not taxed. Corrections count at their last value.",
        }
    )
    payload = {
        "title": f"HireDesk monthly hires, late fees and damage - {month}",
        "content": content,
        "format": fmt,
        "file_name": f"monthly-hires-{month}",
        "direction": "ltr",
    }
    return create_document(db, shop_id=shop_id, doc_type="monthly_report", payload=payload, issued_by=issued_by, month=month)


def _csv_escape(cell) -> str:
    text = "" if cell is None else str(cell)
    # Never let a spreadsheet program run what a user typed as a formula.
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    if any(ch in text for ch in [",", '"', "\n", "\r"]):
        text = '"' + text.replace('"', '""') + '"'
    return text


def build_csv(sections: list[tuple[str, list[str], list[list]]]) -> bytes:
    lines: list[str] = []
    for title, headers, rows in sections:
        lines.append(_csv_escape(f"[{title}]"))
        lines.append(",".join(_csv_escape(h) for h in headers))
        for row in rows:
            lines.append(",".join(_csv_escape(c) for c in row))
        lines.append("")
    return ("\r\n".join(lines)).encode("utf-8")


def export_sections(db, shop_id: str, role: str) -> list[tuple[str, list[str], list[list]]]:
    customers = db.read("customers", {"shop_id": shop_id}, order="id")
    tools = db.read("tools", {"shop_id": shop_id}, order="id")
    bookings = db.read("bookings", {"shop_id": shop_id}, order="id")
    hires = db.read("hires", {"shop_id": shop_id}, order="id")
    repairs = db.read("repairs", {"shop_id": shop_id}, order="id")
    damages = db.read("damages", {"shop_id": shop_id}, order="id")
    sections: list[tuple[str, list[str], list[list]]] = []
    sections.append(
        (
            "Customers",
            ["Customer ID", "Name", "Phone", "Email", "Status"],
            [[c["customer_id"], c["name"], c["phone"], c.get("email") or "", c.get("status")] for c in customers],
        )
    )
    sections.append(
        (
            "Tools",
            ["Tool ID", "Number", "Daily price", "Deposit", "Currency", "Status", "Repair state"],
            [
                [
                    t["tool_id"],
                    t["number"],
                    money.fmt(t.get("daily_price")),
                    money.fmt(t.get("deposit")),
                    t.get("currency"),
                    t.get("status"),
                    t.get("repair_state"),
                ]
                for t in tools
            ],
        )
    )
    sections.append(
        (
            "Bookings",
            ["Booking ID", "Reference", "Customer", "Tool", "From", "To", "Status", "Deposit taken"],
            [
                [
                    b["booking_id"],
                    b.get("reference"),
                    b.get("customer_id"),
                    b.get("tool_id"),
                    str(b.get("from_date")),
                    str(b.get("to_date")),
                    db_mod.booking_effective_status(b),
                    money.fmt(b.get("deposit_taken_amount")),
                ]
                for b in bookings
            ],
        )
    )
    hire_rows = []
    for h in hires:
        snap = db_mod.hire_snapshot(db, shop_id, h["hire_id"])
        if snap is None:
            continue
        f = snap["figures"]
        hire_rows.append(
            [
                h["hire_id"],
                h.get("reference"),
                h.get("customer_id"),
                h.get("tool_id"),
                h.get("status"),
                money.fmt(f["hire_net"]),
                money.fmt(f["hire_vat"]),
                money.fmt(f["late_fee_net"]),
                money.fmt(f["late_fee_vat"]),
                money.fmt(f["waived_amount"]),
                money.fmt(f["damage_total"]),
                money.fmt(f["deposit_taken_amount"]),
                money.fmt(f["deposit_refunded_amount"]),
                money.fmt(f["owed_amount"]),
            ]
        )
    sections.append(
        (
            "Hires",
            [
                "Hire ID",
                "Reference",
                "Customer",
                "Tool",
                "Status",
                "Hire net",
                "Hire VAT",
                "Late net",
                "Late VAT",
                "Waived",
                "Damage",
                "Deposit taken",
                "Deposit returned",
                "Owed",
            ],
            hire_rows,
        )
    )
    sections.append(
        (
            "Repairs",
            ["Repair ID", "Tool", "Reason", "In date", "Out date", "Status"],
            [[r["repair_id"], r["tool_id"], r["reason"], str(r.get("in_date")), str(r.get("out_date") or ""), r.get("status")] for r in repairs],
        )
    )
    sections.append(
        (
            "Damages",
            ["Damage ID", "Hire", "Description", "Cost", "Status"],
            [[d["damage_id"], d["hire_id"], d["description"], money.fmt(d.get("cost_aed")), d.get("status")] for d in damages],
        )
    )
    return sections


def export_document(db, shop_id: str, fmt: str, role: str, issued_by: str) -> dict:
    sections = export_sections(db, shop_id, role)
    if fmt == "csv":
        raw = build_csv(sections)
        fname = "hiredesk-export.csv"
        stored = files_store.store_bytes(shop_id, raw, fname, metadata={"document": "export"})
        return _supersede_and_insert(
            db,
            shop_id=shop_id,
            doc_type="export",
            format_name="csv",
            file_id=stored["file_id"],
            file_name=stored["filename"],
            content_type=CONTENT_TYPES["csv"],
            sha256=uploads.sha256_hex(raw),
            size=len(raw),
            issued_by=issued_by,
        )
    content: list[dict] = []
    for title, headers, rows in sections:
        content.append({"type": "heading", "text": title, "level": 2})
        if rows:
            content.append({"type": "table", "headers": headers, "rows": rows})
        else:
            content.append({"type": "paragraph", "text": "No records."})
    payload = {
        "title": "HireDesk shop data export",
        "content": content,
        "format": "pdf",
        "file_name": "hiredesk-export",
        "direction": "ltr",
    }
    return create_document(db, shop_id=shop_id, doc_type="export", payload=payload, issued_by=issued_by)
