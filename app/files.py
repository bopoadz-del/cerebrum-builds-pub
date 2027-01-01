"""Originals kept byte-for-byte through the storage block, their kind worked out from what is in them.

Only a kind that cannot run anything is shown in the page; every other file is sent as a download. Every answer
carries X-Content-Type-Options: nosniff.
"""

from __future__ import annotations

import base64
import hashlib
import re
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Header
from fastapi.responses import Response

from factory_stamped.store_blocks import run as block_run

from . import store
from .errors import NotFound
from . import clock

router = APIRouter()

#: Kinds that cannot run anything and are shown in the page.
SAFE_KINDS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/bmp": "bmp",
}
OTHER_KINDS = {
    "application/pdf": "pdf",
    "application/zip": "zip",
    "text/html": "html",
}


def sniff(data: bytes) -> tuple[str, bool]:
    """The kind of a file from its bytes only, and whether it is safe to show in the page."""
    head = data[:64]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        kind = "image/png"
    elif head.startswith(b"\xff\xd8\xff"):
        kind = "image/jpeg"
    elif head.startswith((b"GIF87a", b"GIF89a")):
        kind = "image/gif"
    elif len(head) >= 12 and head[0:4] == b"RIFF" and head[8:12] == b"WEBP":
        kind = "image/webp"
    elif head.startswith(b"BM"):
        kind = "image/bmp"
    elif head.startswith(b"%PDF-"):
        kind = "application/pdf"
    elif head.startswith(b"PK\x03\x04"):
        kind = "application/zip"
    else:
        lowered = head.lower()
        if b"<html" in lowered or b"<script" in lowered or b"<!doctype html" in lowered:
            kind = "text/html"
        else:
            kind = "application/octet-stream"
    return kind, kind in SAFE_KINDS


def clean_filename(name: str | None) -> str:
    text = (name or "file").replace("\\", "/").split("/")[-1]
    text = "".join(c for c in text if c.isprintable() and c not in '"\r\n;')
    text = text.strip(". ") or "file"
    return text[:120]


def store_bytes(shop_id: str, owner_type: str, owner_id: str | None, filename: str | None,
                data: bytes, created_by: str) -> dict:
    """Keep the original as uploaded (never rewritten) and record what it is."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        from .errors import Invalid
        raise Invalid("the file is empty", field="file")
    data = bytes(data)
    kind, safe = sniff(data)
    safe_name = clean_filename(filename)
    try:
        kept = block_run("storage", input={
            "content": base64.b64encode(data).decode("ascii"),
            "encoding": "base64",
            "filename": safe_name,
        }, action="store", data_dir=shop_id)
    except Exception as exc:  # noqa: BLE001
        from .errors import StoreUnavailable
        raise StoreUnavailable(f"the file could not be kept: {exc}") from None
    file_id = kept["file_id"]
    digest = hashlib.sha256(data).hexdigest()
    row = {
        "file_id": file_id,
        "shop_id": shop_id,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "filename": safe_name,
        "detected_kind": kind,
        "safe_to_display": safe,
        "size": len(data),
        "sha256": digest,
        "created_at": clock.now(),
        "created_by": created_by,
    }
    store.get().insert("files", row)
    return row


def fetch(shop_id: str, file_id: str) -> tuple[dict, bytes]:
    """One own-shop file: its record and its original bytes."""
    rows = store.get().read("files", {"shop_id": shop_id, "file_id": file_id}, limit=1)
    if not rows:
        raise NotFound("there is no such file here")
    row = rows[0]
    try:
        got = block_run("storage", input={"file_id": file_id}, action="retrieve", data_dir=shop_id)
    except Exception:  # noqa: BLE001
        raise NotFound("there is no such file here") from None
    content = got.get("content")
    if got.get("encoding") == "base64":
        raw = base64.b64decode(content or "")
    else:
        raw = (content or "").encode("utf-8")
    return row, raw


def file_answered(row: dict, raw: bytes, *, download: bool = False, filename: str | None = None) -> Response:
    """A file answer: its kind (never guessed from the name), nosniff always, inline only when it cannot run."""
    kind = row.get("detected_kind") or "application/octet-stream"
    safe = bool(row.get("safe_to_display")) and not download
    name = clean_filename(filename or row.get("filename") or "file")
    disposition = "inline" if safe else "attachment"
    return Response(
        content=raw,
        media_type=kind,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
            "Content-Length": str(len(raw)),
            "Cache-Control": "no-store",
        },
    )


def _caller(authorization: str | None = Header(default=None)):
    from . import deps
    return deps.caller_from_header(authorization)


@router.get("/api/files/{file_id}")
async def get_file(file_id: str, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    row, raw = fetch(caller.shop_id, file_id)
    return file_answered(row, raw)
