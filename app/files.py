"""Encrypted immutable evidence and document originals on top of the storage and file_hasher blocks.

sha256 is computed at upload through file_hasher on a temporary file inside DATA_DIR. Bytes are
encrypted with AES-256-GCM (DATA_ENCRYPTION_KEY) before they reach the storage block and decrypted
only when an authorised person opens the original.
"""
from __future__ import annotations

import base64
import hashlib
import os
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from factory_stamped.store_blocks import run

from .clock import today_iso
from .config import encryption_key_bytes, get_settings
from .errors import AppError, not_found
from .store import store


def _aes() -> AESGCM:
    return AESGCM(encryption_key_bytes())


def encrypt_bytes(raw: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + _aes().encrypt(nonce, raw, None)


def decrypt_bytes(token: bytes) -> bytes:
    if len(token) < 13:
        raise AppError(500, "stored encrypted bytes are not readable")
    nonce, body = token[:12], token[12:]
    return _aes().decrypt(nonce, body, None)


def temp_file(raw: bytes, suffix: str = "") -> Path:
    settings = get_settings()
    settings.ensure_dirs()
    path = settings.tmp_dir / (uuid.uuid4().hex + (suffix or ""))
    path.write_bytes(raw)
    return path


def hash_bytes(raw: bytes, filename: str = "") -> str:
    suffix = Path(filename or "").suffix or ".bin"
    path = temp_file(raw, suffix)
    try:
        res = run("file_hasher", action="hash", input={"file_path": str(path), "algorithms": ["sha256"]})
        if res.get("status") == "success":
            return res["hashes"]["sha256"]
    except Exception:
        pass
    finally:
        try:
            path.unlink()
        except OSError:
            pass
    return hashlib.sha256(raw).hexdigest()


def _folder(customer_id: str, kind: str) -> str:
    safe = "".join(c for c in str(customer_id or "unknown") if c.isalnum() or c in "_-") or "unknown"
    return f"tenant_{safe}/{kind}"


def store_bytes(customer_id: str, kind: str, raw: bytes, filename: str, metadata: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    encrypted = encrypt_bytes(raw)
    encoded = base64.b64encode(encrypted).decode("ascii")
    res = run("storage", action="store",
              input={"action": "store", "content": encoded, "encoding": "base64",
                     "filename": filename or "unnamed", "metadata": metadata or {}},
              data_dir=_folder(customer_id, kind))
    if res.get("status") == "error" or not res.get("file_id"):
        raise AppError(503, f"the file could not be stored: {res.get('error') or 'no file id'}")
    return res


def retrieve_bytes(customer_id: str, kind: str, storage_file_id: str) -> bytes:
    res = run("storage", action="retrieve",
              input={"action": "retrieve", "file_id": storage_file_id},
              data_dir=_folder(customer_id, kind))
    if res.get("status") == "error":
        raise not_found("file")
    content = res.get("content") or ""
    if res.get("encoding") == "base64":
        encrypted = base64.b64decode(content)
    else:
        encrypted = content.encode("utf-8", "surrogatepass")
    try:
        return decrypt_bytes(encrypted)
    except Exception as exc:
        raise AppError(500, f"the stored file could not be decrypted: {type(exc).__name__}") from exc


def _expired(expires_on: Optional[str], tz: Optional[str] = None) -> bool:
    if not expires_on:
        return False
    try:
        return str(expires_on)[:10] < today_iso(tz)
    except Exception:
        return False


def evidence_view(row: dict[str, Any], tz: Optional[str] = None) -> dict[str, Any]:
    return {
        "evidence_id": row["id"], "record_type": row["record_type"], "record_id": row["record_id"],
        "original_filename": row["original_filename"], "sha256": row["sha256"],
        "size_bytes": row["size_bytes"], "uploaded_by_name": row.get("uploaded_by_name"),
        "uploaded_at": row.get("uploaded_at"), "expires_on": row.get("expires_on"),
        "is_expired": _expired(row.get("expires_on"), tz),
        "used_before_count": int(row.get("used_before_count") or 0),
        "previous_evidence_id": row.get("previous_evidence_id"),
        "is_current": bool(row.get("is_current", True)),
    }


def evidence_list(customer_id: str, record_type: str, record_id: str, tz: Optional[str] = None) -> list[dict[str, Any]]:
    rows = store().read("evidence_files", {"customer_id": customer_id, "record_type": record_type, "record_id": record_id},
                        order="uploaded_at")
    return [evidence_view(r, tz) for r in rows]


def record_evidence(customer_id: str, project_id: Optional[str], record_type: str, record_id: str,
                    filename: str, raw: bytes, description: str, expires_on: Optional[str],
                    uploaded_by: str, uploaded_by_name: str) -> dict[str, Any]:
    sha = hash_bytes(raw, filename)
    stored = store_bytes(customer_id, "evidence", raw, filename,
                         metadata={"record_type": record_type, "record_id": record_id, "customer_id": customer_id})
    eid = "ev_" + uuid.uuid4().hex
    row = {
        "id": eid, "customer_id": customer_id, "project_id": project_id or "", "record_type": record_type,
        "record_id": record_id, "storage_file_id": stored["file_id"], "original_filename": filename or "unnamed",
        "sha256": sha, "size_bytes": len(raw), "description": description,
        "uploaded_by": uploaded_by, "uploaded_by_name": uploaded_by_name, "uploaded_at": today_iso() + "T00:00:00+00:00",
        "expires_on": expires_on, "used_before_count": 0, "previous_evidence_id": None,
        "is_current": True, "replaced_by": None, "replacement_reason": None,
    }
    from .clock import now_utc
    row["uploaded_at"] = now_utc().isoformat()
    store().insert("evidence_files", row)
    return row


def replace_evidence(customer_id: str, old: dict[str, Any], filename: str, raw: bytes, reason: str,
                     uploaded_by: str, uploaded_by_name: str) -> dict[str, Any]:
    sha = hash_bytes(raw, filename)
    stored = store_bytes(customer_id, "evidence", raw, filename,
                         metadata={"record_type": old["record_type"], "record_id": old["record_id"],
                                   "customer_id": customer_id, "replaces": old["id"]})
    eid = "ev_" + uuid.uuid4().hex
    from .clock import now_utc
    row = {
        "id": eid, "customer_id": customer_id, "project_id": old.get("project_id"), "record_type": old["record_type"],
        "record_id": old["record_id"], "storage_file_id": stored["file_id"], "original_filename": filename or "unnamed",
        "sha256": sha, "size_bytes": len(raw), "description": old.get("description") or "",
        "uploaded_by": uploaded_by, "uploaded_by_name": uploaded_by_name, "uploaded_at": now_utc().isoformat(),
        "expires_on": old.get("expires_on"), "used_before_count": 0, "previous_evidence_id": old["id"],
        "is_current": True, "replaced_by": None, "replacement_reason": reason,
    }
    with store().transaction() as t:
        t.insert("evidence_files", row)
        t.update("evidence_files", {"is_current": False, "replaced_by": eid, "replacement_reason": reason},
                 {"id": old["id"]})
    return row


def mark_used(customer_id: str, evidence_ids: list[str]) -> None:
    if not evidence_ids:
        return
    st = store()
    for eid in evidence_ids:
        row = st.get("evidence_files", eid)
        if row and row.get("customer_id") == customer_id:
            try:
                st.update("evidence_files", {"used_before_count": int(row.get("used_before_count") or 0) + 1},
                          {"id": eid})
            except Exception:
                pass
