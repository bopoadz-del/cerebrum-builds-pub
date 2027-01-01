"""Shared checks of what a request sends: required fields, money, dates, fixed sets, day ranges, passwords."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from . import clock, money
from .errors import Invalid

MAX_TEXT = 4000


def as_object(body: Any, what: str = "the request body") -> dict:
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise Invalid(f"{what} must be an object of fields")
    return body


def text_of(value: Any, field: str, *, max_len: int = 255, allow_blank: bool = False) -> str:
    if value is None:
        raise Invalid(f"{field} is required", field=field)
    if not isinstance(value, str):
        raise Invalid(f"{field} must be text", field=field)
    if len(value) > max_len:
        raise Invalid(f"{field} is longer than {max_len} characters", field=field)
    out = value.strip()
    if not out and not allow_blank:
        raise Invalid(f"{field} is required", field=field)
    if any(ord(c) < 32 and c not in "\t\n" for c in out):
        raise Invalid(f"{field} holds a character that cannot be accepted", field=field)
    return out


def req_text(data: dict, field: str, *, max_len: int = 255) -> str:
    return text_of(data.get(field), field, max_len=max_len)


def opt_text(data: dict, field: str, *, max_len: int = 255) -> str | None:
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return text_of(value, field, max_len=max_len)


def req_choice(data: dict, field: str, choices: tuple | list) -> str:
    value = data.get(field)
    if value is None:
        raise Invalid(f"{field} is required", field=field)
    if not isinstance(value, str):
        raise Invalid(f"{field} must be one of: {', '.join(choices)}", field=field)
    text = value.strip()
    if text not in choices:
        raise Invalid(f"{field} must be one of: {', '.join(choices)}", field=field)
    return text


def opt_choice(data: dict, field: str, choices: tuple | list) -> str | None:
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return req_choice(data, field, choices)


def req_id(data: dict, field: str) -> str:
    value = data.get(field)
    if value is None:
        raise Invalid(f"{field} is required", field=field)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise Invalid(f"{field} must be the id of a record", field=field)
    text = str(value).strip()
    if not text or len(text) > 80:
        raise Invalid(f"{field} must be the id of a record", field=field)
    return text


def req_date(data: dict, field: str) -> date:
    value = data.get(field)
    if value is None:
        raise Invalid(f"{field} is required", field=field)
    return clock.parse_day(value, field)


def opt_date(data: dict, field: str) -> date | None:
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return clock.parse_day(value, field)


def req_money(data: dict, field: str) -> Decimal:
    value = data.get(field)
    if value is None:
        raise Invalid(f"{field} is required", field=field)
    return money.as_decimal(value, field)


def opt_money(data: dict, field: str) -> Decimal | None:
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return money.as_decimal(value, field)


def day_range(from_date: date, to_date: date, *, max_days: int = 3660) -> list[date]:
    """Every day of the range, both ends included. An end before its start is refused where it is entered."""
    if to_date < from_date:
        raise Invalid("to_date cannot be before from_date", field="to_date")
    span = (to_date - from_date).days
    if span + 1 > max_days:
        raise Invalid(f"a booking is at most {max_days} days", field="to_date")
    return [date.fromordinal(n) for n in range(from_date.toordinal(), to_date.toordinal() + 1)]


def not_future(day: date, field: str, what: str = "a day that has already happened") -> date:
    today = clock.today()
    if day > today:
        raise Invalid(f"{field} cannot be in the future: {what} cannot be dated after today", field=field)
    return day


def email_or_none(data: dict, field: str = "email", *, required: bool = False) -> str | None:
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise Invalid(f"{field} is required", field=field)
        return None
    if not isinstance(value, str):
        raise Invalid(f"{field} must be an e-mail address", field=field)
    text = value.strip()
    if len(text) > 254 or text.count("@") != 1 or " " in text:
        raise Invalid(f"{field} must be an e-mail address", field=field)
    local, _, domain = text.partition("@")
    if not local or not domain or "." not in domain:
        raise Invalid(f"{field} must be an e-mail address", field=field)
    return text
