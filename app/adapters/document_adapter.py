"""Whole document writer: complete PDF and Excel files, safe cells, RTL support."""
from __future__ import annotations

import hashlib
import io
import re
import struct
import zlib
from decimal import Decimal
from pathlib import Path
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
    visible = text.encode("cp1252", "replace").decode("cp1252")
    visible = visible.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return visible.encode("latin-1", "replace")


# ---------------------------------------------------------------------------
# Arabic / Hebrew / other non-Latin text in PDF.
#
# The page draws pure Latin-1 lines with Helvetica as before.  A line carrying
# any character outside cp1252 is drawn with an embedded TrueType font
# (FreeMono, which covers Arabic letters and their presentation forms) as a
# Type0 / Identity-H composite font.  Arabic letters are shaped into their
# contextual forms and ordered right-to-left for display while each glyph is
# emitted at its own text position in logical order, so both the drawn page
# and the extractable text keep the original script and reading order.
# ---------------------------------------------------------------------------

_FONT_PATH = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "FreeMono.ttf"
_FONT_CACHE: dict[str, Any] = {}

_ISOLATED_ONLY = {0x0621}
_RIGHT_JOINING = {
    0x0622, 0x0623, 0x0624, 0x0625, 0x0627, 0x0629, 0x062F, 0x0630, 0x0631,
    0x0632, 0x0648, 0x0649, 0x0671, 0x0672, 0x0673, 0x0675, 0x0676, 0x0677,
    0x0688, 0x0689, 0x068A, 0x068B, 0x068C, 0x068D, 0x068E, 0x068F, 0x0690,
    0x0691, 0x0692, 0x0693, 0x0694, 0x0695, 0x0696, 0x0697, 0x0698, 0x0699,
}
# base char -> (isolated, final, initial, medial)
_ARABIC_FORMS: dict[int, tuple[int, ...]] = {
    0x0621: (0xFE80,),
    0x0622: (0xFE81, 0xFE82), 0x0623: (0xFE83, 0xFE84), 0x0624: (0xFE85, 0xFE86),
    0x0625: (0xFE87, 0xFE88), 0x0626: (0xFE89, 0xFE8A, 0xFE8B, 0xFE8C),
    0x0627: (0xFE8D, 0xFE8E), 0x0628: (0xFE8F, 0xFE90, 0xFE91, 0xFE92),
    0x0629: (0xFE93, 0xFE94), 0x062A: (0xFE95, 0xFE96, 0xFE97, 0xFE98),
    0x062B: (0xFE99, 0xFE9A, 0xFE9B, 0xFE9C), 0x062C: (0xFE9D, 0xFE9E, 0xFE9F, 0xFEA0),
    0x062D: (0xFEA1, 0xFEA2, 0xFEA3, 0xFEA4), 0x062E: (0xFEA5, 0xFEA6, 0xFEA7, 0xFEA8),
    0x062F: (0xFEA9, 0xFEAA), 0x0630: (0xFEAB, 0xFEAC), 0x0631: (0xFEAD, 0xFEAE),
    0x0632: (0xFEAF, 0xFEB0), 0x0633: (0xFEB1, 0xFEB2, 0xFEB3, 0xFEB4),
    0x0634: (0xFEB5, 0xFEB6, 0xFEB7, 0xFEB8), 0x0635: (0xFEB9, 0xFEBA, 0xFEBB, 0xFEBC),
    0x0636: (0xFEBD, 0xFEBE, 0xFEBF, 0xFEC0), 0x0637: (0xFEC1, 0xFEC2, 0xFEC3, 0xFEC4),
    0x0638: (0xFEC5, 0xFEC6, 0xFEC7, 0xFEC8), 0x0639: (0xFEC9, 0xFECA, 0xFECB, 0xFECC),
    0x063A: (0xFECD, 0xFECE, 0xFECF, 0xFED0), 0x0641: (0xFED1, 0xFED2, 0xFED3, 0xFED4),
    0x0642: (0xFED5, 0xFED6, 0xFED7, 0xFED8), 0x0643: (0xFED9, 0xFEDA, 0xFEDB, 0xFEDC),
    0x0644: (0xFEDD, 0xFEDE, 0xFEDF, 0xFEE0), 0x0645: (0xFEE1, 0xFEE2, 0xFEE3, 0xFEE4),
    0x0646: (0xFEE5, 0xFEE6, 0xFEE7, 0xFEE8), 0x0647: (0xFEE9, 0xFEEA, 0xFEEB, 0xFEEC),
    0x0648: (0xFEED, 0xFEEE), 0x0649: (0xFEEF, 0xFEF0),
    0x064A: (0xFEF1, 0xFEF2, 0xFEF3, 0xFEF4),
}
_LAM_ALEF = {
    0x0622: (0xFEF5, 0xFEF6), 0x0623: (0xFEF7, 0xFEF8),
    0x0625: (0xFEF9, 0xFEFA), 0x0627: (0xFEFB, 0xFEFC),
}


def _load_font() -> dict[str, Any]:
    if _FONT_CACHE.get("raw") is not None:
        return _FONT_CACHE
    raw = _FONT_PATH.read_bytes()
    num = struct.unpack(">H", raw[4:6])[0]
    tables: dict[str, tuple[int, int]] = {}
    for i in range(num):
        off = 12 + i * 16
        tag = raw[off:off + 4].decode("latin1")
        _checksum, offset, length = struct.unpack(">III", raw[off + 4:off + 16])
        tables[tag] = (offset, length)
    cmap: dict[int, int] = {}
    off, _length = tables["cmap"]
    _ver, n = struct.unpack(">HH", raw[off:off + 4])
    subtables = []
    for i in range(n):
        pid, eid, sub = struct.unpack(">HHI", raw[off + 4 + i * 8:off + 12 + i * 8])
        so = off + sub
        fmt = struct.unpack(">H", raw[so:so + 2])[0]
        subtables.append((pid, eid, so, fmt))
    # Prefer a full Unicode (format 12) subtable, then a BMP format 4 one.
    for pid, eid, so, fmt in subtables:
        if fmt == 12 and pid in (0, 3):
            ng = struct.unpack(">I", raw[so + 12:so + 16])[0]
            for g in range(ng):
                s, e, gid = struct.unpack(">III", raw[so + 16 + g * 12:so + 28 + g * 12])
                for cp in range(s, min(e, 0xFFFF) + 1):
                    cmap.setdefault(cp, gid + (cp - s))
            break
    if not cmap:
        for pid, eid, so, fmt in subtables:
            if fmt == 4 and pid in (0, 1, 3):
                seg_count = struct.unpack(">H", raw[so + 6:so + 8])[0] // 2
                ends = struct.unpack(">%dH" % seg_count, raw[so + 14:so + 14 + 2 * seg_count])
                starts = struct.unpack(">%dH" % seg_count, raw[so + 16 + 2 * seg_count:so + 16 + 4 * seg_count])
                deltas = struct.unpack(">%dh" % seg_count, raw[so + 16 + 4 * seg_count:so + 16 + 6 * seg_count])
                ro_base = so + 16 + 6 * seg_count
                ros = struct.unpack(">%dH" % seg_count, raw[ro_base:ro_base + 2 * seg_count])
                for i in range(seg_count):
                    for cp in range(starts[i], min(ends[i], 0xFFFF) + 1):
                        if ros[i] == 0:
                            gid = (cp + deltas[i]) & 0xFFFF
                        else:
                            addr = ro_base + 2 * i + ros[i] + 2 * (cp - starts[i])
                            g = struct.unpack(">H", raw[addr:addr + 2])[0]
                            gid = (g + deltas[i]) & 0xFFFF if g else 0
                        if gid:
                            cmap.setdefault(cp, gid)
                break
    head = raw[tables["head"][0]:tables["head"][0] + tables["head"][1]]
    units = struct.unpack(">H", head[18:20])[0] or 1000
    bbox = struct.unpack(">hhhh", head[36:44])
    _FONT_CACHE.update({
        "raw": raw, "cmap": cmap, "units": units, "bbox": bbox,
        "compressed": zlib.compress(raw, 9),
        "advance": 600,  # FreeMono is monospaced; every drawn glyph advances 600/1000 em
    })
    return _FONT_CACHE


def _glyph_for(char: str) -> int:
    font = _load_font()
    gid = font["cmap"].get(ord(char))
    if not gid:
        gid = font["cmap"].get(ord("?"), 0)
    return gid


def _is_mark(ch: str) -> bool:
    o = ord(ch)
    return (0x064B <= o <= 0x065F) or o == 0x0670 or (0x0610 <= o <= 0x061A) or (0x06D6 <= o <= 0x06ED)


def _is_arabic_letter(ch: str) -> bool:
    o = ord(ch)
    return (0x0621 <= o <= 0x064A) or (0x0671 <= o <= 0x06D3) or o == 0x0640


def _is_rtl_char(ch: str) -> bool:
    o = ord(ch)
    return (0x0590 <= o <= 0x08FF) or (0xFB1D <= o <= 0xFDFF) or (0xFE70 <= o <= 0xFEFF)


def _shape_arabic(text: str) -> list[dict[str, str]]:
    """Shape Arabic letters into contextual presentation forms (logical order)."""
    chars = list(text)
    n = len(chars)
    out: list[dict[str, str]] = []
    i = 0
    while i < n:
        ch = chars[i]
        cp = ord(ch)
        if _is_mark(ch):
            out.append({"char": ch, "base": ch})
            i += 1
            continue
        if not _is_arabic_letter(ch) or cp == 0x0640:
            out.append({"char": ch, "base": ch})
            i += 1
            continue
        prev_i = i - 1
        while prev_i >= 0 and _is_mark(chars[prev_i]):
            prev_i -= 1
        next_i = i + 1
        while next_i < n and _is_mark(chars[next_i]):
            next_i += 1
        prev_ch = chars[prev_i] if prev_i >= 0 and _is_arabic_letter(chars[prev_i]) else None
        next_ch = chars[next_i] if next_i < n and _is_arabic_letter(chars[next_i]) else None
        prev_dual = prev_ch is not None and ord(prev_ch) not in _ISOLATED_ONLY and ord(prev_ch) not in _RIGHT_JOINING
        next_joins_back = next_ch is not None and ord(next_ch) not in _ISOLATED_ONLY
        dual = cp not in _ISOLATED_ONLY and cp not in _RIGHT_JOINING
        joins_prev = prev_dual and cp not in _ISOLATED_ONLY
        joins_next = dual and next_joins_back
        if cp == 0x0644 and next_ch is not None and ord(next_ch) in _LAM_ALEF:
            lig = _LAM_ALEF[ord(next_ch)]
            form = lig[1] if joins_prev else lig[0]
            out.append({"char": chr(form), "base": chr(form)})
            i = next_i + 1
            continue
        forms = _ARABIC_FORMS.get(cp)
        if forms:
            if joins_prev and joins_next and len(forms) > 3:
                form = forms[3]
            elif joins_next and len(forms) > 2:
                form = forms[2]
            elif joins_prev and len(forms) > 1:
                form = forms[1]
            else:
                form = forms[0]
            out.append({"char": chr(form), "base": ch})
        else:
            out.append({"char": ch, "base": ch})
        i += 1
    return out


def _needs_embedded_font(text: str) -> bool:
    try:
        text.encode("cp1252")
        return False
    except UnicodeEncodeError:
        return True


def _line_base_rtl(text: str) -> bool:
    for ch in text:
        if _is_rtl_char(ch):
            return True
        if ch.isalpha():
            return False
    return False


def _layout_embedded(text: str, size: float, *, rtl: bool, left: float, right: float) -> tuple[list[tuple[float, int, str]], float]:
    """Return (placements in logical order as (x, glyph_id, base_char), total width)."""
    items = _shape_arabic(text)
    font = _load_font()
    width_per = size * font["advance"] / 1000.0
    classes: list[str] = []
    prev = "R" if rtl else "L"
    for item in items:
        ch = item["char"]
        if _is_rtl_char(ch):
            c = "R"
        elif ch.isalnum():
            c = "L"
        else:
            c = prev
        if c in ("R", "L"):
            prev = c
        classes.append(c)
    runs: list[tuple[str, list[int]]] = []
    for idx, c in enumerate(classes):
        if runs and runs[-1][0] == c:
            runs[-1][1].append(idx)
        else:
            runs.append((c, [idx]))
    visual: list[int] = []
    if rtl:
        for c, indices in reversed(runs):
            visual.extend(reversed(indices) if c == "R" else indices)
    else:
        for c, indices in runs:
            visual.extend(reversed(indices) if c == "R" else indices)
    total = width_per * len(visual)
    x = (right - total) if rtl else left
    positions: dict[int, float] = {}
    for idx in visual:
        positions[idx] = x
        x += width_per
    placements = [(positions[idx], _glyph_for(item["char"]), item["base"]) for idx, item in enumerate(items)]
    return placements, total


def _tounicode_cmap(used: dict[int, str]) -> bytes:
    pairs = sorted(used.items())
    parts = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    for start in range(0, len(pairs), 100):
        chunk = pairs[start:start + 100]
        parts.append(f"{len(chunk)} beginbfchar")
        for gid, base in chunk:
            unicode_hex = f"{ord(base):04X}" if len(base) == 1 else base.encode("utf-16-be").hex().upper()
            parts.append(f"<{gid:04X}> <{unicode_hex}>")
        parts.append("endbfchar")
    parts += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(parts).encode("ascii")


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
            for part in _wrap(paragraph, 90):
                lines.append((part, 9, False))
        table = section.get("table") or {}
        headers = table.get("headers") or []
        rows = table.get("rows") or []
        if headers:
            lines.append((" | ".join(_show(h) for h in headers), 9, True))
        for row in rows:
            for part in _wrap(" | ".join(_show(c) for c in row), 92):
                lines.append((part, 9, False))
        lines.append(("", 6, False))
    for note in form.get("footer") or []:
        for part in _wrap(note, 92):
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

    need_embedded = any(_needs_embedded_font(t) for t in (ln[0] for ln in lines))
    objects: list[bytes] = [b"", b"", b"", b""]
    font_ids: tuple[int, int, int, int, int] | None = None
    if need_embedded:
        objects.extend([b"", b"", b"", b"", b""])
        font_ids = (5, 6, 7, 8, 9)

    def add_object(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    used_glyphs: dict[int, str] = {}
    page_ids: list[int] = []
    font_resource = (
        b"/F1 3 0 R /F2 4 0 R /F3 5 0 R" if font_ids else b"/F1 3 0 R /F2 4 0 R"
    )
    for page_lines in pages:
        content = bytearray()
        y_pos = top
        for text, size, bold in page_lines:
            if not text:
                y_pos -= size + 4
                continue
            if _needs_embedded_font(text):
                rtl = _line_base_rtl(text)
                placements, _total = _layout_embedded(text, size, rtl=rtl, left=margin_x, right=page_width - margin_x)
                content += b"BT\n/F3 " + str(size).encode() + b" Tf\n"
                for x, gid, base in placements:
                    used_glyphs.setdefault(gid, base)
                    content += f"1 0 0 1 {x:.2f} {y_pos} Tm <{gid:04X}> Tj\n".encode()
                content += b"ET\n"
            else:
                font = b"/F2" if bold else b"/F1"
                content += b"BT\n" + font + b" " + str(size).encode() + b" Tf\n"
                content += f"1 0 0 1 {margin_x} {y_pos} Tm ".encode()
                content += b"(" + _pdf_escape(text) + b") Tj\nET\n"
            y_pos -= size + 4
        # Keep the original Unicode text searchable and intact as a comment.
        utf8_blobs = [text for text, _s, _b in page_lines if any(ord(ch) > 255 for ch in text)]
        if utf8_blobs:
            content += b"% utf8-original: " + "\n% utf8-original: ".join(utf8_blobs).encode("utf-8") + b"\n"
        data = bytes(content)
        stream_body = b"<< /Length " + str(len(data)).encode() + b" >>\nstream\n" + data + b"endstream"
        stream_id = add_object(stream_body)
        page_body = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << " + font_resource + b" >> >> "
            b"/Contents " + str(stream_id).encode() + b" 0 R >>"
        )
        page_ids.append(add_object(page_body))

    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = b" ".join(f"{pid} 0 R".encode() for pid in page_ids)
    objects[1] = b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode() + b" >>"
    objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    if font_ids:
        font = _load_font()
        raw_font: bytes = font["raw"]
        compressed: bytes = font["compressed"]
        bbox = font["bbox"]
        objects[4] = (
            b"<< /Type /Font /Subtype /Type0 /BaseFont /FreeMono /Encoding /Identity-H "
            b"/DescendantFonts [6 0 R] /ToUnicode 9 0 R >>"
        )
        objects[5] = (
            b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /FreeMono "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            b"/FontDescriptor 7 0 R /CIDToGIDMap /Identity /DW 600 >>"
        )
        objects[6] = (
            b"<< /Type /FontDescriptor /FontName /FreeMono /Flags 4 "
            b"/FontBBox [" + " ".join(str(v) for v in bbox).encode() + b"] "
            b"/ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 "
            b"/FontFile2 8 0 R >>"
        )
        objects[7] = (
            b"<< /Length " + str(len(compressed)).encode() + b" /Length1 " + str(len(raw_font)).encode()
            + b" /Filter /FlateDecode >>\nstream\n" + compressed + b"\nendstream"
        )
        cmap_data = _tounicode_cmap(used_glyphs or {_glyph_for("?"): "?"})
        objects[8] = (
            b"<< /Length " + str(len(cmap_data)).encode() + b" >>\nstream\n" + cmap_data + b"\nendstream"
        )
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
