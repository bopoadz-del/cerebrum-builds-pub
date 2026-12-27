"""Adapter over the pulled storage block: per-customer files, kept as uploaded, with the product's own SHA-256."""

from __future__ import annotations

import base64
import hashlib
from typing import Any

from factory_stamped.store_blocks import run

from app.core.errors import AppError, not_found, unavailable


def _call(action: str, customer_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = run("storage", action=action, input=payload, data_dir=customer_id)
    except RuntimeError as exc:
        message = str(exc)
        if "file_not_found" in message:
            raise not_found("The stored file was not found") from exc
        raise AppError(503, f"The storage block refused the call: {message}") from exc
    except Exception as exc:  # noqa: BLE001
        raise unavailable("The storage block could not be reached") from exc
    if not isinstance(result, dict):
        raise unavailable("The storage block gave no answer")
    return result


def store_bytes(
    customer_id: str,
    content: bytes,
    filename: str,
    *,
    owner: str,
    ncr_id: str | None = None,
) -> dict[str, Any]:
    if not isinstance(content, (bytes, bytearray)):
        raise AppError(422, "photo must be uploaded as a file", field="photo")
    raw = bytes(content)
    digest = hashlib.sha256(raw).hexdigest()
    metadata: dict[str, Any] = {"owner": owner}
    if ncr_id:
        metadata["ncr_id"] = ncr_id
    result = _call(
        "store",
        customer_id,
        {
            "content": base64.b64encode(raw).decode("ascii"),
            "encoding": "base64",
            "filename": filename or "upload",
            "metadata": metadata,
        },
    )
    file_id = result.get("file_id")
    if not file_id:
        raise unavailable("The storage block did not return a file id")
    if result.get("sha256") and result["sha256"] != digest:
        raise unavailable("The storage block's file hash did not match the uploaded bytes")
    return {
        "file_id": file_id,
        "hash": digest,
        "filename": result.get("filename") or filename or "upload",
        "size": int(result.get("size") or len(raw)),
        "stored_at": result.get("stored_at"),
    }


def retrieve_bytes(customer_id: str, file_id: str) -> tuple[bytes, dict[str, Any]]:
    result = _call("retrieve", customer_id, {"file_id": file_id})
    encoding = result.get("encoding")
    content = result.get("content")
    if encoding == "base64":
        raw = base64.b64decode(content or "")
    elif encoding == "utf-8":
        raw = (content or "").encode("utf-8")
    else:
        raise unavailable("The storage block returned an unknown encoding")
    meta = {
        "file_id": file_id,
        "filename": result.get("filename") or "upload",
        "metadata": result.get("metadata") or {},
        "stored_at": result.get("stored_at"),
        "size": result.get("size"),
    }
    return raw, meta
