"""Detects a file's kind from its magic bytes only; never from its name or the sender's claim."""

from __future__ import annotations

import re
from typing import Any

SAFE_INLINE_KINDS = ("image/jpeg", "image/png", "image/gif", "image/webp")


def sniff(raw: bytes) -> dict[str, Any]:
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return {"content_type": "application/octet-stream", "kind": "application/octet-stream", "inline": False}
    data = bytes(raw)
    if data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        mime = "image/gif"
    elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime = "image/webp"
    elif data.startswith(b"%PDF-"):
        mime = "application/pdf"
    elif data.startswith(b"PK\x03\x04"):
        mime = "application/zip"
    elif data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        mime = "application/octet-stream"
    else:
        mime = "application/octet-stream"
        if b"\x00" not in data and len(data) <= 4_000_000:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text is not None and all(ch.isprintable() or ch in "\n\r\t" for ch in text):
                # Only plain text with no markup is named text/plain; HTML and script are never named so.
                if not re.search(r"<\s*(script|html|svg|iframe|object|embed)\b", text, re.IGNORECASE):
                    mime = "text/plain"
    inline = mime in SAFE_INLINE_KINDS
    return {"content_type": mime, "kind": mime, "inline": inline}
