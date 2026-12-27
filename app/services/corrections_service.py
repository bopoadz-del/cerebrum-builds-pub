"""Shared correction engine: whitelists, role rules, value parsing, history in the same transaction, audit evidence."""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.config import policy
from app.core import roles, time as clock
from app.core.auth import Principal
from app.core.errors import conflict, forbidden, unprocessable
from app.db import repo
from app.integrations import audit_adapter

_FOUR_PLACES = Decimal("0.0001")

WHITELISTS = {
    "pour": policy.POUR_CORRECTABLE_FIELDS,
    "inspection": policy.INSPECTION_CORRECTABLE_FIELDS,
    "reading": policy.READING_CORRECTABLE_FIELDS,
    "removal": policy.REMOVAL_CORRECTABLE_FIELDS,
    "cylinder_set": policy.CYLINDER_SET_CORRECTABLE_FIELDS,
    "cylinder_break": policy.CYLINDER_BREAK_CORRECTABLE_FIELDS,
    "non_conformance": policy.NCR_CORRECTABLE_FIELDS,
}


def require_whitelisted(record_type: str, field: str) -> str:
    allowed = WHITELISTS.get(record_type, ())
    if field not in allowed:
        raise unprocessable(f"field must be one of {', '.join(allowed)}", field="field")
    return field


def authorize(principal: Principal, record_type: str, *, entered_by: str | None, locked: bool) -> None:
    """Unlocked: owner, quality manager, the member who entered it, or a role that may create that record type.
    Locked (closed or called-off): only owner or quality manager, and the refusal names those roles."""
    if principal.role == "owner":
        return
    if locked:
        if principal.role == "quality_manager":
            return
        raise forbidden(
            "This record is locked. Only owner or quality_manager may correct a locked record",
            roles=("owner", "quality_manager"),
        )
    if principal.role == "quality_manager":
        return
    if entered_by and principal.user_id == entered_by:
        return
    if roles.role_may_create(principal.role, record_type):
        return
    raise forbidden("You do not hold the right to correct this record")


def require_change(old: Any, new: Any) -> None:
    if _equal(old, new):
        raise unprocessable(
            "new_value is the same as the current value: a correction must change the value",
            field="new_value",
        )


def _equal(old: Any, new: Any) -> bool:
    if old is None:
        old = ""
    if new is None:
        new = ""
    if isinstance(old, Decimal) or isinstance(new, Decimal):
        try:
            return Decimal(str(old)) == Decimal(str(new))
        except (InvalidOperation, ValueError):
            return False
    if isinstance(old, (date, datetime)) or isinstance(new, (date, datetime)):
        return repo.as_text(old) == repo.as_text(new)
    if isinstance(old, list) or isinstance(new, list):
        return old == new
    return repo.as_text(old) == repo.as_text(new)


def text_value(value: Any, *, field: str = "new_value") -> str:
    return repo.require_text(value, field)


def date_value(value: Any) -> date:
    return clock.parse_date(value, field="new_value")


def datetime_value(value: Any) -> datetime:
    return clock.parse_datetime(value, field="new_value")


def decimal_value(value: Any, *, minimum: Decimal | None = None, allow_zero: bool = True) -> Decimal:
    text = repo.require_text(value, "new_value")
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise unprocessable("new_value must be a number", field="new_value") from exc
    if not number.is_finite():
        raise unprocessable("new_value must be a finite number", field="new_value")
    if minimum is not None:
        if allow_zero and number < minimum:
            raise unprocessable(f"new_value must be {minimum} or more", field="new_value")
        if not allow_zero and number <= minimum:
            raise unprocessable(f"new_value must be more than {minimum}", field="new_value")
    if number < 0 and minimum is None:
        raise unprocessable("new_value must not be below zero", field="new_value")
    return number.quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)


def integer_value(value: Any, *, minimum: int = 0) -> int:
    text = repo.require_text(value, "new_value")
    try:
        number = int(text)
    except ValueError as exc:
        raise unprocessable("new_value must be a whole number", field="new_value") from exc
    if str(number) != text.strip().lstrip("+") and not (text.strip().startswith("+") and str(number) == text.strip()[1:]):
        # allow "01"? reject only obvious non-integers such as "1.5"
        try:
            if Decimal(text) != Decimal(number):
                raise unprocessable("new_value must be a whole number", field="new_value")
        except InvalidOperation as exc:
            raise unprocessable("new_value must be a whole number", field="new_value") from exc
    if number < minimum:
        raise unprocessable(f"new_value must be {minimum} or more", field="new_value")
    return number


def integer_list_value(value: Any) -> list[int]:
    text = repo.require_text(value, "new_value").strip()
    raw: Any
    if text.startswith("["):
        try:
            raw = json.loads(text)
        except ValueError as exc:
            raise unprocessable("new_value must be a list of whole days, such as 7,14,28", field="new_value") from exc
        if not isinstance(raw, list):
            raise unprocessable("new_value must be a list of whole days, such as 7,14,28", field="new_value")
    else:
        raw = [part.strip() for part in text.split(",") if part.strip()]
    days: list[int] = []
    for item in raw:
        if isinstance(item, bool):
            raise unprocessable("break ages must be whole numbers of days", field="new_value")
        try:
            number = int(item)
            if isinstance(item, float) and not float(item).is_integer():
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise unprocessable("break ages must be whole numbers of days", field="new_value") from exc
        if number < 1:
            raise unprocessable("each break age must be 1 day or more", field="new_value")
        days.append(number)
    if not days:
        raise unprocessable("new_value must give at least one break age", field="new_value")
    return days


def choice_value(value: Any, choices: tuple[str, ...]) -> str:
    text = repo.require_text(value, "new_value")
    if text not in choices:
        raise unprocessable(f"new_value must be one of {', '.join(choices)}", field="new_value")
    return text


def write_history(
    t: Any,
    customer_id: str,
    record_type: str,
    record_id: str,
    field: str,
    old_value: Any,
    new_value: Any,
    reason: str,
    principal: Principal,
    changed_at: datetime | None = None,
) -> str:
    return repo.insert_history(
        t,
        customer_id,
        record_type,
        record_id,
        "correction",
        field,
        old_value,
        new_value,
        reason,
        principal.user_id,
        changed_at,
    )


def audit_locked(
    customer_id: str,
    principal: Principal,
    record_type: str,
    record_id: str,
    field: str,
    old_value: Any,
    new_value: Any,
    reason: str,
) -> None:
    audit_adapter.log(
        customer_id,
        principal.user_id,
        "correction.locked",
        resource_type=record_type,
        resource_id=record_id,
        details={
            "field": field,
            "old_value": repo.as_text(old_value),
            "new_value": repo.as_text(new_value),
            "reason": reason,
        },
    )


def audit_take_back(
    customer_id: str,
    principal: Principal,
    record_type: str,
    record_id: str,
    action_name: str,
    old_value: Any,
    new_value: Any,
    reason: str,
) -> None:
    audit_adapter.log(
        customer_id,
        principal.user_id,
        action_name,
        resource_type=record_type,
        resource_id=record_id,
        details={
            "old_value": repo.as_text(old_value),
            "new_value": repo.as_text(new_value),
            "reason": reason,
        },
    )
