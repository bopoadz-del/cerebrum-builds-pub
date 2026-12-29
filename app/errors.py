"""Refusal shapes: 422 naming the field, 401 no sign-in, 403 not allowed, 404 invisible/absent, 409 state clash."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse


class ApiRefusal(HTTPException):
    pass


def refuse(status_code: int, detail: str, field: str | None = None) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail, headers=None)


def missing(field: str) -> HTTPException:
    return HTTPException(status_code=422, detail=f"{field}: this field is required")


def bad_value(field: str, message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=f"{field}: {message}")


def not_found(what: str = "record") -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} was not found")


def forbidden(message: str = "you are not allowed to do this") -> HTTPException:
    return HTTPException(status_code=403, detail=message)


def unauthorized(message: str = "sign in is required") -> HTTPException:
    return HTTPException(status_code=401, detail=message)


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=f"state: {message}")


def require_fields(body: dict[str, Any], fields: tuple[str, ...]) -> None:
    for name in fields:
        value = body.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise missing(name)


def require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise bad_value(field, "text is required")
    return value.strip()


def register_handlers(app: FastAPI) -> None:
    from . import db as dbmod

    @app.exception_handler(dbmod.TryAgain)
    async def try_again_handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "another change was in the way; try again", "try_again": True})

    @app.exception_handler(dbmod.Refused)
    async def db_refused_handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):
            content: dict[str, Any] = {"detail": detail.get("message", str(detail))}
            content.update(detail)
        else:
            content = {"detail": str(detail)}
        return JSONResponse(status_code=exc.status_code, content=content, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": "the product could not finish this request"})
