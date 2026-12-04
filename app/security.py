"""Edge security: bearer authentication and validation helpers.

Authentication is required on every /v1 route. Authorisation is enforced at
the store boundary too (every read and write is tenant-scoped), so a valid
token for one tenant can never see another tenant's row.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional

from fastapi import HTTPException, Request

from app import tenancy


def authenticate(request: Request) -> tenancy.Principal:
    header = request.headers.get("authorization") or request.headers.get("Authorization")
    try:
        return tenancy.resolve_tenant(header)
    except tenancy.TenancyError:
        raise HTTPException(
            status_code=401,
            detail="authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )


RESERVED_KEYS = {
    "tenant_id",
    "user_id",
    "organisation_id",
    "organization_id",
    "project_id",
    "permissions",
    "allowed_domains",
    "domain",
    "context",
}


def clean_payload(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="request body must be a JSON object")
    return {k: v for k, v in payload.items() if k not in RESERVED_KEYS}


def _coerce(name: str, wanted: str, value: Any) -> Any:
    if wanted in ("int", "integer"):
        if isinstance(value, bool):
            raise ValueError
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value.strip())
        raise ValueError
    if wanted in ("float", "number"):
        if isinstance(value, bool):
            raise ValueError
        return float(value)
    if wanted in ("str", "string"):
        if isinstance(value, (dict, list)):
            raise ValueError
        return str(value)
    if wanted in ("bool", "boolean"):
        if isinstance(value, bool):
            return value
        raise ValueError
    return value


def validate_fields(fields: List[str], constraints: Dict[str, Dict[str, Any]], payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate only the capability's own fields, as its model declares them."""
    out: Dict[str, Any] = {}
    for name in fields:
        rules = constraints.get(name) or {}
        value = payload.get(name)
        # A value the edge cannot tell from absent is absent: whitespace around
        # a string is not part of the value, and a string of nothing but
        # whitespace is no value at all. Normalising here means the record that
        # is stored is the same value the handler evaluates, so two names that
        # differ only in surrounding whitespace cannot become two items.
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            if rules.get("required"):
                raise HTTPException(
                    status_code=422,
                    detail="%s is required" % name,
                    headers={"X-Rejected-Field": '"%s"' % name},
                )
            continue
        wanted = str(rules.get("type") or "str")
        try:
            value = _coerce(name, wanted, value)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=422,
                detail="%s must be a %s" % (name, wanted),
                headers={"X-Rejected-Field": '"%s"' % name},
            )
        allowed = rules.get("allowed_values")
        if allowed and value not in allowed:
            raise HTTPException(
                status_code=422,
                detail="%s must be one of: %s" % (name, ", ".join(str(a) for a in allowed)),
                headers={
                    "X-Rejected-Field": '"%s"' % name,
                    "X-Rejection-Reason": "not_allowed",
                    "X-Allowed-Values": json.dumps(list(allowed)),
                },
            )
        max_length = rules.get("max_length")
        if isinstance(value, str) and max_length is not None and len(value) > int(max_length):
            raise HTTPException(
                status_code=422,
                detail="%s is longer than %s characters" % (name, max_length),
                headers={"X-Rejected-Field": '"%s"' % name},
            )
        if rules.get("format") == "datetime" and isinstance(value, str):
            from datetime import datetime

            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(
                    status_code=422,
                    detail="%s must be an ISO-8601 datetime" % name,
                    headers={"X-Rejected-Field": '"%s"' % name},
                )
        low = rules.get("min")
        high = rules.get("max")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if low is not None and value < low:
                raise HTTPException(status_code=422, detail="%s must be >= %s" % (name, low))
            if high is not None and value > high:
                raise HTTPException(status_code=422, detail="%s must be <= %s" % (name, high))
        out[name] = value
    return out
