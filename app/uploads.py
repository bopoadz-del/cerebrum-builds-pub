"""Upload kind detection from the bytes and safe serving headers.

Any bytes are stored as uploaded.  The kind is worked out from what is in
the file, never from its name or from what the sender says.  Only safe
raster image kinds are shown inline; everything else is served as an
attachment with X-Content-Type-Options: nosniff.
"""

from __future__ import annotations

import hashlib

#: Raster image kinds that cannot run anything in a browser.
SAFE_IMAGES: dict[str, tuple[str, str]] = {
    "png": ("image/png", "png"),
    "jpeg": ("image/jpeg", "jpg"),
    "gif": ("image/gif", "gif"),
    "webp": ("image/webp", "webp"),
}
BINARY = "application/octet-stream"


def detect_kind(content: bytes) -> tuple[str, str, bool]:
    """(kind, content_type, is_image) from the first bytes."""
    head = content[:64] if content else b""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png", True
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg", "image/jpeg", True
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return "gif", "image/gif", True
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "image/webp", True
    return "binary", BINARY, False


def content_type_of(content: bytes) -> str:
    return detect_kind(content)[1]


def is_image_kind(content: bytes) -> bool:
    return detect_kind(content)[2]


def safe_filename(name: str | None, default: str = "upload.bin") -> str:
    if not name:
        return default
    base = name.replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*')
    cleaned = cleaned[:200].strip(". ")
    return cleaned or default


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def header_filename(name: str) -> str:
    """A latin-1-safe form of the file name for Content-Disposition."""
    cleaned = safe_filename(name).encode("ascii", "ignore").decode("ascii").strip(". ")
    return cleaned or "upload.bin"


def serve_headers(content: bytes, filename: str) -> tuple[dict[str, str], str, bool]:
    """Headers, content type and whether the file is shown inline."""
    kind, content_type, inline = detect_kind(content)
    safe = header_filename(filename)
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    }
    if inline:
        headers["Content-Disposition"] = f'inline; filename="{safe}"'
        headers["Cache-Control"] = "private, no-store"
    else:
        headers["Content-Disposition"] = f'attachment; filename="{safe}"'
        headers["Content-Type"] = BINARY
        content_type = BINARY
    return headers, content_type, inline
