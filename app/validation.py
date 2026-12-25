"""Request validation: required fields, fixed sets, types, dates, money and password length.

Every refusal is HTTP 422 naming the offending field, and nothing is stored before validation
passes. Routes pass the JSON body as a plain dict so the field names are exactly the plan's.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from fastapi import Request

from .errors import field_error
from .money import D, q2

MISSING = object()


async def json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        raise field_error("body", "a JSON object is required")
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise field_error("body", "a JSON object is required")
    return data


def has(body: dict[str, Any], field: str) -> bool:
    return field in body and body[field] is not None


def require_fields(body: dict[str, Any], fields: Iterable[str]) -> None:
    for field in fields:
        if field not in body or body[field] is None or (isinstance(body[field], str) and not body[field].strip()):
            raise field_error(field, "is required")


def need_str(value: Any, field: str, *, max_len: int = 4000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise field_error(field, "must be text that is not empty")
    text = value.strip()
    if len(text) > max_len:
        raise field_error(field, f"must be at most {max_len} characters")
    return text


def opt_str(body: dict[str, Any], field: str, *, max_len: int = 4000) -> str | None:
    if not has(body, field):
        return None
    return need_str(body[field], field, max_len=max_len)


def need_text_allow_empty(value: Any, field: str, *, max_len: int = 8000) -> str:
    if not isinstance(value, str):
        raise field_error(field, "must be text")
    if len(value) > max_len:
        raise field_error(field, f"must be at most {max_len} characters")
    return value


def fixed_set(value: Any, field: str, allowed: Iterable[str]) -> str:
    choices = list(allowed)
    if not isinstance(value, str) or value not in choices:
        raise field_error(field, f"must be one of {', '.join(choices)}")
    return value


def opt_fixed_set(body: dict[str, Any], field: str, allowed: Iterable[str]) -> str | None:
    if not has(body, field):
        return None
    return fixed_set(body[field], field, allowed)


def _to_decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise field_error(field, "must be a number")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise field_error(field, "must be a finite number")
    try:
        number = D(value)
    except (InvalidOperation, ValueError):
        raise field_error(field, "must be a number")
    if not number.is_finite():
        raise field_error(field, "must be a finite number")
    return number


def need_decimal(
    value: Any,
    field: str,
    *,
    places: int | None = None,
    positive: bool = False,
    nonnegative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    number = _to_decimal(value, field)
    if places is not None:
        quant = Decimal(1).scaleb(-places)
        if number != number.quantize(quant):
            raise field_error(field, f"must have at most {places} decimal places")
        number = number.quantize(quant)
    if positive and number <= 0:
        raise field_error(field, "must be greater than zero")
    if nonnegative and number < 0:
        raise field_error(field, "must not be negative")
    if not nonnegative and not allow_zero and number == 0:
        raise field_error(field, "must not be zero")
    return number


def need_money(value: Any, field: str, *, positive: bool = True) -> Decimal:
    """An amount to the cent (at most two decimal places)."""
    return need_decimal(value, field, places=2, positive=positive, nonnegative=True)


def need_hours(value: Any, field: str = "hour_meter") -> Decimal:
    return need_decimal(value, field, places=3, positive=False, nonnegative=True)


def opt_money(body: dict[str, Any], field: str, *, positive: bool = True) -> Decimal | None:
    if not has(body, field):
        return None
    return need_money(body[field], field, positive=positive)


def need_int(value: Any, field: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    if isinstance(value, bool) or value is None:
        raise field_error(field, "must be a whole number")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        number = int(value.strip())
    else:
        raise field_error(field, "must be a whole number")
    if minimum is not None and number < minimum:
        raise field_error(field, f"must be {minimum} or more")
    if maximum is not None and number > maximum:
        raise field_error(field, f"must be {maximum} or less")
    return number


def opt_int(body: dict[str, Any], field: str, *, minimum: int | None = None) -> int | None:
    if not has(body, field):
        return None
    return need_int(body[field], field, minimum=minimum)


def parse_id(value: Any, field: str = "id") -> int:
    return need_int(value, field, minimum=1)


def at_least_one(body: dict[str, Any], fields: Iterable[str], message: str | None = None) -> None:
    names = list(fields)
    if not any(has(body, name) for name in names):
        first = names[0]
        raise field_error(first, message or f"at least one of {', '.join(names)} is required")


def one_of_choice(value: Any, field: str, allowed: Iterable[str]) -> str:
    return fixed_set(value, field, allowed)


def validate_password(value: Any, field: str = "password") -> str:
    """The product states 12 to 128 characters and refuses both ends in words."""
    if not isinstance(value, str) or not value.strip():
        raise field_error(field, "a password is required")
    if len(value) < 12:
        raise field_error(field, "the password is too short: it must be at least 12 characters")
    if len(value) > 128:
        raise field_error(field, "the password is too long: it must be at most 128 characters")
    return value


def query_or_none(request: Request, name: str) -> str | None:
    value = request.query_params.get(name)
    if value is None or not value.strip():
        return None
    return value.strip()


def canonical_money(value: Any) -> str:
    return format(q2(value), "f")
