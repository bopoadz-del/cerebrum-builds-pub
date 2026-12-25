"""Whole document writer: complete PDF and Excel files, safe cells, RTL support."""
from __future__ import annotations

import hashlib
import io
import re
from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError
from app.adapters import database_adapter as db
from app.adapters import file_storage_adapter as storage

DASH = "—"


def _show(value: Any) -> str:
    if value is None:
        return DASH
    if value == "":
        return DASH
    return str(value)


def _wrap(text: str, width: int = 96) -> list[str]:
    text = _show(text).replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for raw in text.split("\n"):
        if len(raw) <= width:
            out.append(raw)
        else:
            for i in range(0, len(raw), width):
                out.append(raw[i:i + width])
    return out or [""]


def _pdf_escape(text: str) -> bytes:
    # Standard Helvetica is WinAnsi; keep every original byte available in comments
    # and metadata while drawing a readable approximation for non-Latin scripts.
    visible = text.encode("cp1252", "replace").decode("cp1252")
    visible = visible.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return visible.encode("latin-1", "replace")


def _pdf_document(form: dict[str, Any]) -> bytes:
    lines: list[tuple[str, int, bool]] = []  # text, size, bold
    title = _show(form.get("title"))
    subtitle = _show(form.get("subtitle"))
    lines.append((title, 16, True))
    if subtitle and subtitle != DASH:
        lines.append((subtitle, 11, False))
    lines.append(("", 8, False))
    for label, value in form.get("meta") or []:
        lines.append((f"{label}: {_show(value)}", 9, False))
    lines.append(("", 8, False))
    for section in form.get("sections") or []:
        heading = section.get("heading") or ""
        if heading:
            lines.append((str(heading), 12, True))
        for paragraph in section.get("paragraphs") or []:
            for part in _wrap(paragraph, 96):
                lines.append((part, 9, False))
        table = section.get("table") or {}
        headers = table.get("headers") or []
        rows = table.get("rows") or []
        if headers:
            lines.append((" | ".join(_show(h) for h in headers), 9, True))
        for row in rows:
            for part in _wrap(" | ".join(_show(c) for c in row), 100):
                lines.append((part, 9, False))
        lines.append(("", 6, False))
    for note in form.get("footer") or []:
        for part in _wrap(note, 100):
            lines.append((part, 8, False))

    page_width, page_height = 595, 842
    margin_x, top, bottom = 40, page_height - 48, 42
    pages: list[list[tuple[str, int, bool]]] = []
    current: list[tuple[str, int, bool]] = []
    y = top
    for text, size, bold in lines:
        leading = size + 4
        if y - leading < bottom:
            pages.append(current)
            current = []
            y = top
        current.append((text, size, bold))
        y -= leading
    if current or not pages:
        pages.append(current)

    objects: list[bytes] = []

    def add_object(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # Reserve ids: 1 catalog, 2 pages, 3 regular font, 4 bold font
    objects.extend([b"", b"", b"", b""])
    page_ids: list[int] = []
    for page_lines in pages:
        content = bytearray()
        content += b"BT\n"
        y_pos = top
        last_font = None
        for text, size, bold in page_lines:
            font = b"/F2" if bold else b"/F1"
            if font != last_font:
                content += font + b" " + str(size).encode() + b" Tf\n"
                last_font = font
            content += b"1 0 0 1 40 " + str(y_pos).encode() + b" Tm "
            content += b"(" + _pdf_escape(text) + b") Tj\n"
            y_pos -= size + 4
        content += b"ET\n"
        # Keep the original Unicode text searchable and intact as a comment.
        utf8_blobs = []
        for text, _s, _b in page_lines:
            if any(ord(ch) > 255 for ch in text):
                utf8_blobs.append(text)
        if utf8_blobs:
            content += b"% utf8-original: " + "\n% utf8-original: ".join(utf8_blobs).encode("utf-8") + b"\n"
        data = bytes(content)
        stream_body = b"<< /Length " + str(len(data)).encode() + b" >>\nstream\n" + data + b"endstream"
        stream_id = add_object(stream_body)
        page_body = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            b"/Contents " + str(stream_id).encode() + b" 0 R >>"
        )
        page_ids.append(add_object(page_body))

    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = b" ".join(f"{pid} 0 R".encode() for pid in page_ids)
    objects[1] = b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode() + b" >>"
    objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    info_id = add_object(
        b"<< /Producer (Building Maintenance Platform document_writer) /Title " +
        b"<FEFF" + _show(form.get("title")).encode("utf-16-be").hex().upper().encode() + b">" +
        b" /Subject <FEFF" + _show(form.get("subtitle")).encode("utf-16-be").hex().upper().encode() + b"> >>"
    )
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R /Info " + str(info_id).encode() + b" 0 R >>\n"
        b"startxref\n" + str(xref_start).encode() + b"\n%%EOF\n"
    )
    return bytes(out)


def _safe_cell(value: Any) -> Any:
    if value is None:
        return DASH
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return float(value) if isinstance(value, Decimal) else value
    text = str(value)
    if text == "":
        return DASH
    # Never let a user-typed value be run as a spreadsheet formula.
    stripped = text.lstrip(" \t\r\n")
    if text[:1] in ("=", "+", "-", "@") or stripped[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _contains_rtl_text(value: Any) -> bool:
    if isinstance(value, str):
        return any("\u0590" <= ch <= "\u08ff" or "\ufb1d" <= ch <= "\ufdff" for ch in value)
    if isinstance(value, dict):
        return any(_contains_rtl_text(k) or _contains_rtl_text(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_contains_rtl_text(v) for v in value)
    return False


def _xlsx_document(form: dict[str, Any]) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except Exception as exc:  # noqa: BLE001
        raise ApiError(503, "openpyxl is required to write Excel documents") from exc
    wb = Workbook()
    ws = wb.active
    sheet_title = str(form.get("kind") or "report")[:31]
    ws.title = sheet_title
    if form.get("rtl") or _contains_rtl_text(form):
        ws.sheet_view.rightToLeft = True
    wrap = Alignment(wrap_text=True, vertical="top")
    max_col = 1
    for section in form.get("sections") or []:
        table = section.get("table") or {}
        max_col = max(max_col, len(table.get("headers") or []), *( [len(r) for r in (table.get("rows") or [])] or [0] ))
    max_col = max(max_col, 2)

    row_index = 1

    def put(values: list[Any], *, bold: bool = False, size: int = 10, fill: str | None = None):
        nonlocal row_index
        for col, val in enumerate(values, start=1):
            cell = ws.cell(row=row_index, column=col, value=_safe_cell(val))
            cell.alignment = wrap
            cell.font = Font(bold=bold, size=size)
            if fill:
                cell.fill = PatternFill("solid", fgColor=fill)
        row_index += 1

    ws.cell(row=row_index, column=1, value=_safe_cell(form.get("title"))).font = Font(bold=True, size=15)
    ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=max_col)
    row_index += 1
    if form.get("subtitle"):
        ws.cell(row=row_index, column=1, value=_safe_cell(form.get("subtitle"))).font = Font(bold=True, size=11)
        ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=max_col)
        row_index += 1
    row_index += 1
    for label, value in form.get("meta") or []:
        put([label, value])
    row_index += 1
    for section in form.get("sections") or []:
        heading = section.get("heading")
        if heading:
            ws.cell(row=row_index, column=1, value=_safe_cell(heading)).font = Font(bold=True, size=12)
            row_index += 1
        for paragraph in section.get("paragraphs") or []:
            ws.cell(row=row_index, column=1, value=_safe_cell(paragraph)).alignment = wrap
            ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=max_col)
            row_index += 1
        table = section.get("table") or {}
        headers = table.get("headers") or []
        if headers:
            put(headers, bold=True, fill="D9E2F3")
        for row in table.get("rows") or []:
            put(list(row))
        row_index += 1
    for note in form.get("footer") or []:
        ws.cell(row=row_index, column=1, value=_safe_cell(note)).alignment = wrap
        ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=max_col)
        row_index += 1
    from openpyxl.utils import get_column_letter
    for col in range(1, max_col + 1):
        letter = get_column_letter(col)
        ws.column_dimensions[letter].width = 28 if col > 1 else 36
    wb.properties.title = _show(form.get("title"))
    wb.properties.subject = _show(form.get("subtitle"))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render(form: dict[str, Any]) -> dict[str, Any]:
    pdf = _pdf_document(form)
    xlsx = _xlsx_document(form)
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", str(form.get("filename_base") or form.get("kind") or "document")).strip("-") or "document"
    return {
        "pdf": pdf,
        "xlsx": xlsx,
        "pdf_filename": base + ".pdf",
        "xlsx_filename": base + ".xlsx",
        "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
        "xlsx_sha256": hashlib.sha256(xlsx).hexdigest(),
        "pdf_size": len(pdf),
        "xlsx_size": len(xlsx),
    }


def create_files(
    conn,
    tenant_id: str,
    form: dict[str, Any],
    *,
    resource_type: str,
    resource_id: str,
    owner_id: str | None = None,
    uploaded_by: str | None = None,
) -> dict[str, Any]:
    rendered = render(form)
    pdf_row = storage.store_file(
        conn, tenant_id, rendered["pdf_filename"], rendered["pdf"], "application/pdf",
        resource_type=resource_type, resource_id=resource_id, owner_id=owner_id,
        kind=f"{form.get('kind', 'doc')}_pdf", uploaded_by=uploaded_by,
    )
    xlsx_row = storage.store_file(
        conn, tenant_id, rendered["xlsx_filename"], rendered["xlsx"],
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        resource_type=resource_type, resource_id=resource_id, owner_id=owner_id,
        kind=f"{form.get('kind', 'doc')}_xlsx", uploaded_by=uploaded_by,
    )
    return {
        "pdf_file_id": pdf_row["id"],
        "xlsx_file_id": xlsx_row["id"],
        "pdf_sha256": rendered["pdf_sha256"],
        "xlsx_sha256": rendered["xlsx_sha256"],
        "pdf_size": rendered["pdf_size"],
        "xlsx_size": rendered["xlsx_size"],
        "pdf_filename": rendered["pdf_filename"],
        "xlsx_filename": rendered["xlsx_filename"],
    }
