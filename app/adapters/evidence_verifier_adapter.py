"""evidence_verifier adapter: SHA-256 document hashes and chained integrity records.

``store`` hashes a certificate document; ``verify`` recomputes a chained entry's
hash and fails on tampered content.  The chain itself is persisted in the
product's audit table (see app/audit.py).
"""

from __future__ import annotations

import hashlib


def sha256_content(content) -> str:
    if isinstance(content, str):
        data = content.encode("utf-8")
    elif isinstance(content, (bytes, bytearray)):
        data = bytes(content)
    else:
        data = str(content).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def chain_hash(prev_hash: str, seq: int, actor_user_id: str | None, action: str,
               entity_type: str | None, entity_id: str | None, before_json: str | None,
               after_json: str | None, created_at: str) -> str:
    material = "|".join([
        str(prev_hash),
        str(seq),
        str(actor_user_id or ""),
        str(action or ""),
        str(entity_type or ""),
        str(entity_id or ""),
        str(before_json or ""),
        str(after_json or ""),
        str(created_at or ""),
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def verify_entry(entry: dict) -> bool:
    expected = chain_hash(
        entry["prev_hash"], entry["audit_id"], entry.get("actor_user_id"), entry["action"],
        entry.get("entity_type"), entry.get("entity_id"), entry.get("before_json"),
        entry.get("after_json"), entry["created_at"],
    )
    return expected == entry.get("entry_hash")


def store_document(content) -> dict:
    return {"sha256": sha256_content(content)}


def verify_document(content, expected_sha256: str) -> dict:
    actual = sha256_content(content)
    return {"valid": actual == expected_sha256, "sha256": actual, "expected": expected_sha256}
