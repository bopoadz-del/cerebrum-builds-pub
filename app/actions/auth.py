"""auth — authenticate a token and authorise one permission.

Two decisions, both real: is this token one the deployment knows (the
platform token, a tenant token, or an operator-issued API key), and does the
role the caller declares carry the permission it asks for. The Store auth
block is consulted for its own verdict and the answer reports both, so a
disagreement is visible instead of hidden behind one boolean.

Tokens are compared by hash and never returned; only a fingerprint leaves.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any, Dict, List

from app.actions._support import accept, digest, refuse, requested, request_digest
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "auth"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["auth"]

#: Platform-wide role vocabulary — the roles this installer recognises. It is
#: not program content: a track pack never names a platform role.
ROLE_PERMISSIONS: Dict[str, List[str]] = {
    "admin": ["read", "write", "delete", "publish", "validate", "audit", "grade"],
    "faculty": ["read", "write", "grade", "validate", "audit"],
    "examiner": ["read", "grade", "validate"],
    "learner": ["read", "submit"],
    "readonly": ["read"],
}


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def _known_tokens() -> List[str]:
    """Every credential the deployment was given — from the environment only."""
    raw: List[str] = []
    platform = os.getenv("PLATFORM_TOKEN") or ""
    if platform:
        raw.append(platform)
    for pair in (os.getenv("TENANT_TOKENS") or "").split(","):
        token = pair.split(":", 1)[0].strip()
        if token:
            raw.append(token)
    for key in (os.getenv("PLATFORM_API_KEYS") or "").split(","):
        key = key.strip()
        if key:
            raw.append(key)
    return raw


def _matches(token: str) -> bool:
    if not token:
        return False
    wanted = _fingerprint(token)
    return any(hmac.compare_digest(wanted, _fingerprint(known))
               for known in _known_tokens())


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    token = str(payload.get("token") or payload.get("api_key") or "")
    role = str(payload.get("role") or "readonly").strip().lower()
    permission = str(payload.get("permission") or "read").strip().lower()
    granted = list(ROLE_PERMISSIONS.get(role, []))

    answer = execute(
        "auth",
        {"api_key": token, "role": role, "block": permission},
        action="validate",
    )
    if answer.get("status") == "error":
        return refuse(CAPABILITY_ID, str(answer.get("error")), block="auth")

    authenticated = _matches(token) or os.getenv("PLATFORM_ALLOW_ANON_AUTH") == "true"
    authorized = authenticated and permission in granted
    reason = (
        "granted" if authorized
        else "unknown_role" if role not in ROLE_PERMISSIONS
        else "permission_not_granted" if authenticated
        else "credential_not_recognised"
    )
    result = dict(requested(payload))
    result.update({
        "request_digest": request_digest(payload),
        "token_fingerprint": _fingerprint(token),
        "authenticated": authenticated,
        "valid": authorized,
        "authorized": authorized,
        "reason": reason,
        "role": role,
        "permission": permission,
        "granted": granted,
        "known_credentials": len(_known_tokens()),
        "block_verdict": {
            "valid": bool(answer.get("valid", answer.get("authorized", False))),
            "reason": answer.get("reason"),
        },
        "decision_digest": digest({
            "fingerprint": _fingerprint(token), "role": role,
            "permission": permission, "authorized": authorized,
        }),
    })
    return accept(CAPABILITY_ID, result)
