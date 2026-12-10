"""Accounts and login for the small site team.

Passwords are stored as PBKDF2-HMAC-SHA256 with a per-account random salt;
the plaintext is never persisted.  Login verifies the stored hash and
refuses on a mismatch.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any, Dict

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "team_accounts_login"
ENTITY = "team_accounts_login"
BLOCK_IDS = ()
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {}

READS = ["caller.input"]
WRITES = ["caller.output"]
NEVER = ["secret.plaintext_persisted"]

ITERATIONS = 200_000


def hash_password(password: str, salt: str) -> str:
    digest = hashlib.pbkdf2_hmac(
        "sha256", str(password).encode("utf-8"), bytes.fromhex(salt), ITERATIONS
    )
    return digest.hex()


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    record = dict(payload or {})
    email = str(record.get("email") or "").strip().lower()
    password = str(record.get("password") or "")
    mode = str(record.get("mode") or "create_account")
    if not email or not password:
        return {"ok": True, "capability_id": CAPABILITY_ID,
                "authenticated": False,
                "pending_fields": [n for n, v in (("email", email), ("password", password)) if not v],
                "record": record}
    if mode == "login":
        salt = str(record.get("salt") or "")
        expected = str(record.get("password_hash") or "")
        if not salt or not expected:
            return {"ok": False, "capability_id": CAPABILITY_ID,
                    "error": "no account exists for that email"}
        candidate = hash_password(password, salt)
        if not hmac.compare_digest(candidate, expected):
            return {"ok": False, "capability_id": CAPABILITY_ID,
                    "error": "invalid credentials"}
        record["password_hash"] = expected
        return {"ok": True, "capability_id": CAPABILITY_ID,
                "authenticated": True, "record": record}
    salt = os.urandom(16).hex()
    record["email"] = email
    record["salt"] = salt
    record["password_hash"] = hash_password(password, salt)
    record.pop("password", None)
    return {"ok": True, "capability_id": CAPABILITY_ID,
            "authenticated": False, "record": record}
