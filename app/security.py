"""Edge validation and response hygiene.

Every external input is validated at the edge: a JSON body must be an object,
identity fields come from the principal, and error bodies carry the reason --
never a secret.
"""

from __future__ import annotations

import re
from typing import Any

SAFE_SECRET_KEYS = frozenset(
    {"token", "authorization", "password", "secret", "api_key", "master_key", "key"}
)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def is_email(value: Any) -> bool:
    return isinstance(value, str) and bool(_EMAIL.match(value.strip()))


def is_field_name(name: Any) -> bool:
    return isinstance(name, str) and bool(_FIELD_NAME.match(name))


def redact(value: Any) -> Any:
    """Strip anything token-shaped from a value that may be logged or returned."""
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if str(k).lower() in SAFE_SECRET_KEYS else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def rejection_headers(field: str, reason: str, allowed: list[Any]) -> dict[str, str]:
    import json as _json

    return {
        "X-Rejected-Field": _json.dumps(field),
        "X-Rejection-Reason": reason,
        "X-Allowed-Values": _json.dumps(allowed),
    }
