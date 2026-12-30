"""Adapter over the storage Store block for every upload and generated file.

Stores under a folder per shop, records file id, name, detected kind, size,
sha256, uploader and time in the product's own rows, retrieves exact bytes,
and refuses another shop's file id as not found.
"""

from __future__ import annotations

import base64
import binascii

from factory_stamped.store_blocks import run

from app import uploads


def store_bytes(shop_id: str, content: bytes, filename: str | None, metadata: dict | None = None) -> dict:
    """Store bytes as uploaded and describe the stored file."""
    safe_name = uploads.safe_filename(filename)
    kind, content_type, is_image = uploads.detect_kind(content)
    encoded = base64.b64encode(content).decode("ascii")
    result = run(
        "storage",
        input={
            "content": encoded,
            "encoding": "base64",
            "filename": safe_name,
            "metadata": {"shop_id": shop_id, **(metadata or {})},
        },
        action="store",
        data_dir=f"shop_{shop_id}",
    )
    file_id = result.get("file_id")
    if not file_id:
        raise RuntimeError("storage block did not return a file id")
    return {
        "file_id": file_id,
        "filename": safe_name,
        "kind": kind,
        "content_type": content_type,
        "is_image": is_image,
        "size": len(content),
        "sha256": uploads.sha256_hex(content),
    }


def retrieve_bytes(shop_id: str, file_id: str) -> tuple[bytes, str] | None:
    """Exact stored bytes of one file of this shop, or None."""
    try:
        result = run(
            "storage",
            input={"file_id": file_id},
            action="retrieve",
            data_dir=f"shop_{shop_id}",
        )
    except Exception:  # noqa: BLE001 - missing or another shop's file is not found
        return None
    if not isinstance(result, dict):
        return None
    content = result.get("content")
    if not isinstance(content, str):
        return None
    if result.get("encoding") == "base64":
        try:
            raw = base64.b64decode(content)
        except (binascii.Error, ValueError):
            return None
    else:
        raw = content.encode("utf-8")
    return raw, str(result.get("filename") or "file")


def file_exists(shop_id: str, file_id: str) -> bool:
    try:
        result = run("storage", input={"file_id": file_id}, action="exists", data_dir=f"shop_{shop_id}")
    except Exception:  # noqa: BLE001
        return False
    return bool(isinstance(result, dict) and result.get("exists"))


def delete_file(shop_id: str, file_id: str) -> bool:
    try:
        result = run("storage", input={"file_id": file_id}, action="delete", data_dir=f"shop_{shop_id}")
    except Exception:  # noqa: BLE001
        return False
    return bool(isinstance(result, dict) and result.get("deleted"))
