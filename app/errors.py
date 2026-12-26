"""Uniform refusals: HTTP 401, 404 and 422 naming the field."""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(self, status_code: int, detail: Any, *, field: Optional[str] = None,
                 missing_fields: Optional[list[str]] = None) -> None:
        super().__init__(str(detail))
        self.status_code = status_code
        self.detail = detail
        self.field = field
        self.missing_fields = missing_fields or []


def unauthorized(message: str = "sign-in is required") -> AppError:
    return AppError(401, message)


def forbidden(message: str = "not allowed") -> AppError:
    return AppError(403, message)


def not_found(what: str = "record") -> AppError:
    return AppError(404, f"{what} not found")


def conflict(message: str) -> AppError:
    return AppError(409, message)


def unprocessable(message: str, field: Optional[str] = None, *, missing_fields: Optional[list[str]] = None) -> AppError:
    return AppError(422, message, field=field, missing_fields=missing_fields)


def error_response(error: AppError) -> JSONResponse:
    body: dict[str, Any] = {"detail": error.detail}
    if error.field:
        body["field"] = error.field
    if error.missing_fields:
        body["missing_fields"] = error.missing_fields
    return JSONResponse(status_code=error.status_code, content=body)


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, (list, dict, tuple)) and len(value) == 0)


def require_fields(data: Mapping[str, Any], required: Iterable[str]) -> None:
    missing = [name for name in required if name not in data or is_blank(data.get(name))]
    if missing:
        raise AppError(422, f"missing required field{'s' if len(missing) > 1 else ''}: {', '.join(missing)}",
                       field=missing[0], missing_fields=missing)


def require_fixed(data: Mapping[str, Any], field: str, allowed: Iterable[str], *, required: bool = True) -> None:
    allowed_list = list(allowed)
    if field not in data or data.get(field) is None:
        if required:
            raise AppError(422, f"missing required field: {field}", field=field, missing_fields=[field])
        return
    value = data.get(field)
    if value not in allowed_list:
        raise AppError(422, f"{field} must be one of: {', '.join(allowed_list)}", field=field)


def require_int_range(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise AppError(422, f"{field} must be a whole number from {low} to {high}", field=field)
    return value
