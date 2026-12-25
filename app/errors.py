"""Product errors and their JSON envelope.

401 no sign-in, 403 wrong role, 404 unknown or foreign record, 409 state conflict with how the
record now stands, 422 field error, 503 store unavailable or busy. Never a bare 500 for what the
store or a caller caused.
"""

from __future__ import annotations

from typing import Any


class ProductError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        field: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.field = field
        self.extra = dict(extra or {})
        super().__init__(message)

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {"error": self.message, "detail": self.message, "reason": self.message}
        if self.field:
            out["field"] = self.field
        out.update(self.extra)
        return out


def unauthorized(message: str = "sign in first") -> ProductError:
    return ProductError(401, message)


def forbidden(message: str = "this role may not do that") -> ProductError:
    return ProductError(403, message)


def not_found(message: str = "record not found") -> ProductError:
    return ProductError(404, message)


def field_error(field: str, message: str) -> ProductError:
    text = message if field in message else f"{field}: {message}"
    return ProductError(422, text, field=field)


def conflict(message: str, current_state: Any = None, **extra: Any) -> ProductError:
    body = dict(extra)
    if current_state is not None:
        body["current_state"] = current_state
    return ProductError(409, message, extra=body)


def unavailable(message: str) -> ProductError:
    return ProductError(503, message)
