"""Domain errors and the HTTP handlers that answer them."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    """A refusal with the HTTP status and words a caller is answered with."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        field: str | None = None,
        roles: tuple[str, ...] | list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.field = field
        self.roles = tuple(roles) if roles else None
        self.extra = dict(extra or {})


def unauthorized(detail: str = "Sign in is required") -> AppError:
    return AppError(401, detail)


def forbidden(detail: str, *, roles: tuple[str, ...] | list[str] | None = None) -> AppError:
    return AppError(403, detail, roles=roles)


def not_found(detail: str = "Record not found") -> AppError:
    return AppError(404, detail)


def conflict(detail: str, *, field: str | None = None, roles: tuple[str, ...] | list[str] | None = None) -> AppError:
    return AppError(409, detail, field=field, roles=roles)


def unprocessable(detail: str, *, field: str | None = None) -> AppError:
    return AppError(422, detail, field=field)


def unavailable(detail: str = "The product store is unavailable") -> AppError:
    return AppError(503, detail)


def _content(error: AppError) -> dict[str, Any]:
    body: dict[str, Any] = {"detail": error.detail, "error": error.detail}
    if error.field:
        body["field"] = error.field
    if error.roles:
        body["roles"] = list(error.roles)
    body.update(error.extra)
    return body


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_content(exc))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = list(first.get("loc") or [])
        field_name = None
        for part in reversed(loc):
            if part not in ("body", "query", "path", "header"):
                field_name = str(part)
                break
        message = first.get("msg") or "A required field is missing or malformed"
        detail = f"{field_name}: {message}" if field_name else message
        safe_errors = []
        for item in errors:
            safe_errors.append(
                {
                    "loc": [str(part) for part in item.get("loc", [])],
                    "msg": str(item.get("msg", "")),
                    "type": str(item.get("type", "")),
                }
            )
        body: dict[str, Any] = {"detail": detail, "error": detail, "errors": safe_errors}
        if field_name:
            body["field"] = field_name
        return JSONResponse(status_code=422, content=body)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": detail, "error": detail},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, exc: Exception) -> JSONResponse:
        detail = "The server could not complete the request"
        return JSONResponse(status_code=500, content={"detail": detail, "error": detail})
