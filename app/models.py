"""Request validation helpers and reply shapes for Handy."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from fastapi import HTTPException

from . import config

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = ("customer", "contractor", "admin")
TRADE_CATEGORIES = ("plumbing", "delivery_driving", "painting", "carpentry")
JOB_STATUSES = ("open", "awarded", "in_progress", "marked_done", "paid", "closed", "cancelled")
BID_STATUSES = ("active", "awarded", "rejected", "withdrawn", "cancelled")
CERTIFICATE_STATUSES = ("pending", "approved", "rejected", "revoked")
INVOICE_KINDS = ("award", "completion", "correction")
EXPORT_KINDS = ("jobs", "bids", "invoices")
EXPORT_FORMATS = ("csv", "pdf")
NOTIFICATION_CHANNELS = ("email",)
DECISIONS = ("approved", "rejected")
CORRECTABLE_JOB_FIELDS = ("description", "location_text", "preferred_date", "trade_category")
MIN_PASSWORD_LENGTH = 8


def unprocessable(field: str, reason: str) -> HTTPException:
    return HTTPException(status_code=422, detail=f"{field}: {reason}")


def forbidden(reason: str) -> HTTPException:
    return HTTPException(status_code=403, detail=reason)


def not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} not found")


def conflict(reason: str) -> HTTPException:
    return HTTPException(status_code=409, detail=reason)


def unauthorized(reason: str = "authentication required") -> HTTPException:
    return HTTPException(status_code=401, detail=reason)


async def request_parameters(request) -> dict:
    """Query parameters, with a JSON request body merged in for GET filters."""
    merged = {k: v for k, v in request.query_params.items()}
    try:
        body = await request.json()
    except Exception:
        body = None
    if isinstance(body, dict):
        for key, value in body.items():
            if value is not None and (key not in merged or merged.get(key) in (None, "")):
                merged[key] = value
    return merged


async def read_json_object(request) -> dict:
    try:
        data = await request.json()
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        raise unprocessable("body", "request body must be valid JSON")
    if not isinstance(data, dict):
        raise unprocessable("body", "request body must be a JSON object")
    return data


def require_fields(data: dict, fields) -> None:
    for field in fields:
        if field not in data or data[field] is None:
            raise unprocessable(field, "field is required")
        if isinstance(data[field], str) and not data[field].strip():
            raise unprocessable(field, "field is required")


def require_text(data: dict, field: str, *, max_len: int = 4000) -> str:
    if field not in data or data[field] is None:
        raise unprocessable(field, "field is required")
    value = data[field]
    if not isinstance(value, str) or not value.strip():
        raise unprocessable(field, "must be a non-empty string")
    text = value.strip()
    if len(text) > max_len:
        raise unprocessable(field, f"must be at most {max_len} characters")
    return text


def require_fixed(value, field: str, options, *, required: bool = True):
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise unprocessable(field, "field is required")
        return None
    if not isinstance(value, str):
        raise unprocessable(field, f"must be one of {', '.join(options)}")
    text = value.strip()
    if text not in options:
        raise unprocessable(field, f"must be one of {', '.join(options)}, not {text!r}")
    return text


def require_roles(value, field: str = "roles") -> list[str]:
    if value is None:
        raise unprocessable(field, "field is required")
    if not isinstance(value, list) or not value:
        raise unprocessable(field, "must be a non-empty list of roles")
    roles: list[str] = []
    for item in value:
        if not isinstance(item, str) or item.strip() not in ROLES:
            raise unprocessable(field, f"each role must be one of {', '.join(ROLES)}")
        role = item.strip()
        if role not in roles:
            roles.append(role)
    return roles


def require_email(value, field: str = "email") -> str:
    if value is None or not isinstance(value, str) or not value.strip():
        raise unprocessable(field, "field is required")
    email = value.strip().lower()
    if not EMAIL_RE.match(email):
        raise unprocessable(field, "must be a valid email address")
    return email


def require_password(value, field: str = "password") -> str:
    if value is None or not isinstance(value, str) or not value:
        raise unprocessable(field, "field is required")
    if len(value) < MIN_PASSWORD_LENGTH:
        raise unprocessable(field, f"must be at least {MIN_PASSWORD_LENGTH} characters")
    return value


def require_date(value, field: str, *, not_before=None) -> str:
    if value is None or not isinstance(value, str) or not value.strip():
        raise unprocessable(field, "field is required")
    text = value.strip()
    try:
        from datetime import date as _date
        parsed = _date.fromisoformat(text)
    except ValueError:
        raise unprocessable(field, "must be an ISO date (YYYY-MM-DD)")
    if len(text) != 10:
        raise unprocessable(field, "must be an ISO date (YYYY-MM-DD)")
    if not_before is not None and parsed < not_before:
        raise unprocessable(field, f"must not be before today ({not_before.isoformat()})")
    return parsed.isoformat()


def require_bool(value, field: str, *, default: bool = False) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise unprocessable(field, "must be true or false")
    return value


def parse_date_query(value, field: str):
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    try:
        from datetime import date as _date
        parsed = _date.fromisoformat(text)
    except ValueError:
        raise unprocessable(field, "must be an ISO date (YYYY-MM-DD)")
    if len(text) != 10:
        raise unprocessable(field, "must be an ISO date (YYYY-MM-DD)")
    return parsed


# ---- reply builders ----

def money_out(value) -> float | None:
    if value is None or value == "":
        return None
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


def profile_list(parties) -> dict:
    """Party profiles keyed by role: {"customer": "cus_...", ...}."""
    return {p["role"]: p["profile_id"] for p in parties}


def user_reply(user, roles, parties=None) -> dict:
    reply = {
        "user_id": user["user_id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "roles": list(roles),
    }
    if parties is not None:
        reply["profiles"] = profile_list(parties)
    return reply


def job_reply(row, totals: dict | None = None, names: dict | None = None) -> dict:
    agreed = fee = vat = net = None
    if totals:
        agreed = totals.get("agreed_price_aed")
        fee = totals.get("fee_aed")
        vat = totals.get("vat_aed")
        net = totals.get("contractor_net_aed")
    reply = {
        "job_id": row["job_id"],
        "customer_profile_id": row["customer_profile_id"],
        "trade_category": row["trade_category"],
        "description": row["description"],
        "location_text": row["location_text"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "preferred_date": row["preferred_date"],
        "budget_aed": money_out(row["budget_aed"]),
        "currency": row["currency"],
        "tax_inclusive": bool(row["tax_inclusive"]),
        "status": row["status"],
        "agreed_price_aed": money_out(agreed),
        "fee_aed": money_out(fee),
        "vat_aed": money_out(vat),
        "contractor_net_aed": money_out(net),
        "created_at": row["created_at"],
    }
    if names:
        reply["customer_name"] = names.get("customer_name")
        reply["contractor_name"] = names.get("contractor_name")
    return reply


def bid_reply(row, contractor_name: str | None = None) -> dict:
    reply = {
        "bid_id": row["bid_id"],
        "job_id": row["job_id"],
        "contractor_profile_id": row["contractor_profile_id"],
        "amount_aed": money_out(row["amount_aed"]),
        "currency": row["currency"],
        "duration_days": row["duration_days"],
        "note": row["note"],
        "status": row["status"],
        "created_at": row["created_at"],
    }
    if contractor_name is not None:
        reply["contractor_name"] = contractor_name
    return reply


def certificate_reply(row, *, detail: bool = False) -> dict:
    reply = {
        "certificate_id": row["certificate_id"],
        "contractor_profile_id": row["contractor_profile_id"],
        "trade_category": row["trade_category"],
        "certificate_type": row["certificate_type"],
        "certificate_number": row["certificate_number"],
        "expires_on": row["expires_on"],
        "status": row["status"],
        "document_sha256": row["document_sha256"],
    }
    if detail:
        reply.update({
            "version": row["version"],
            "reviewed_by_user_id": row["reviewed_by_user_id"],
            "reviewed_at": row["reviewed_at"],
            "reason": row["reason"],
            "revoked_by_user_id": row["revoked_by_user_id"],
            "document_filename": row["document_filename"],
            "document_text": row["document_text"],
            "created_at": row["created_at"],
        })
    return reply


def invoice_reply(row) -> dict:
    reply = {
        "invoice_id": row["invoice_id"],
        "job_id": row["job_id"],
        "version": row["version"],
        "kind": row["kind"],
        "status": row["status"],
        "agreed_price_aed": money_out(row["agreed_price_aed"]),
        "fee_aed": money_out(row["fee_aed"]),
        "vat_aed": money_out(row["vat_aed"]),
        "contractor_net_aed": money_out(row["contractor_net_aed"]),
        "currency": row["currency"],
        "issued_at": row["issued_at"],
        "rounding_rule": row["rounding_rule"],
        "tax_inclusive": bool(row["tax_inclusive"]) if row["tax_inclusive"] is not None else False,
    }
    for key in ("customer_profile_id", "customer_name", "contractor_profile_id", "contractor_name"):
        if key in row.keys():
            reply[key] = row[key]
    return reply


def ledger_reply(row) -> dict:
    return {
        "entry_id": row["entry_id"],
        "job_id": row["job_id"],
        "entry_type": row["entry_type"],
        "amount_aed": money_out(row["amount_aed"]),
        "currency": row["currency"],
        "created_at": row["created_at"],
        "actor_user_id": row["actor_user_id"],
    }


def audit_reply(row) -> dict:
    def _load(text):
        if text is None:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return text

    return {
        "audit_id": row["audit_id"],
        "actor_user_id": row["actor_user_id"],
        "actor_email": row["actor_email"],
        "action": row["action"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "before": _load(row["before_json"]),
        "after": _load(row["after_json"]),
        "created_at": row["created_at"],
        "prev_hash": row["prev_hash"],
        "entry_hash": row["entry_hash"],
    }


def notification_reply(row) -> dict:
    return {
        "notification_id": row["notification_id"],
        "to_user_id": row["to_user_id"],
        "channel": row["channel"],
        "subject": row["subject"],
        "status": row["status"],
        "sent": bool(row["sent"]),
        "attempts": row["attempts"],
        "message_id": row["message_id"],
        "error": row["error"],
        "created_at": row["created_at"],
    }


def hold_snapshot(row) -> dict:
    return {
        "hold_id": row["hold_id"],
        "job_id": row["job_id"],
        "agreed_price_aed": money_out(row["agreed_price_aed"]),
        "fee_aed": money_out(row["fee_aed"]),
        "vat_aed": money_out(row["vat_aed"]),
        "contractor_net_aed": money_out(row["contractor_net_aed"]),
        "hold_total_aed": money_out(row["hold_total_aed"]),
        "currency": row["currency"],
        "tax_inclusive": bool(row["tax_inclusive"]),
        "rounding_rule": row["rounding_rule"],
        "created_at": row["created_at"],
    }
