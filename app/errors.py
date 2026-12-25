"""Plain errors and request parsing shared by every route."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status_code: int, message: str, field: str | None = None, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.field = field
        self.extra = extra or {}


def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    body: dict[str, Any] = {"detail": exc.message, "message": exc.message}
    if exc.field:
        body["field"] = exc.field
    body.update(exc.extra)
    return JSONResponse(status_code=exc.status_code, content=body)


def _file_from_value(value: Any) -> dict[str, Any] | None:
    """Turn a JSON/multipart file value into {filename, content(bytes), content_type, declared_size}."""
    if value is None:
        return None
    if isinstance(value, dict):
        filename = str(value.get("filename") or value.get("name") or "upload.bin")
        content_type = str(value.get("content_type") or value.get("mime") or "application/octet-stream")
        if "content_bytes" in value and isinstance(value["content_bytes"], (bytes, bytearray)):
            content = bytes(value["content_bytes"])
        elif "content_base64" in value:
            import base64
            try:
                content = base64.b64decode(str(value["content_base64"]), validate=True)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(422, "the file content_base64 is not valid base64", field=filename) from exc
        elif "content" in value:
            raw = value["content"]
            content = raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode("utf-8")
        else:
            content = b""
        declared = value.get("size")
        return {"filename": filename, "content": content, "content_type": content_type, "declared_size": declared}
    if isinstance(value, (bytes, bytearray)):
        return {"filename": "upload.bin", "content": bytes(value), "content_type": "application/octet-stream", "declared_size": None}
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{"):
            try:
                return _file_from_value(json.loads(text))
            except Exception:  # noqa: BLE001
                pass
        return {"filename": "upload.txt", "content": value.encode("utf-8"), "content_type": "text/plain", "declared_size": None}
    return None


async def read_payload(request: Request, file_fields: tuple[str, ...] = ("file",)) -> dict[str, Any]:
    """Read JSON, form or multipart into a plain dict; never trust the content type alone."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        data: dict[str, Any] = {}
        for key in form.keys():
            values = form.getlist(key)
            value: Any = values[-1] if values else None
            if hasattr(value, "filename") and hasattr(value, "read"):
                raw = await value.read()
                data[key] = {
                    "filename": getattr(value, "filename", None) or "upload.bin",
                    "content": raw,
                    "content_type": getattr(value, "content_type", None) or "application/octet-stream",
                }
            elif key in file_fields and isinstance(value, str):
                parsed = _file_from_value(value)
                data[key] = parsed if parsed is not None else value
            else:
                data[key] = value
        return data
    raw = await request.body()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(422, "the request body is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ApiError(422, "the request body must be a JSON object")
    for field in file_fields:
        if field in parsed and parsed[field] is not None:
            parsed[field] = _file_from_value(parsed[field])
    return parsed


def require_fields(data: dict[str, Any], fields: list[str] | tuple[str, ...]) -> None:
    for field in fields:
        if field not in data or data[field] is None:
            raise ApiError(422, f"{field} is required", field=field)
        value = data[field]
        if isinstance(value, str) and not value.strip():
            raise ApiError(422, f"{field} is required", field=field)
        if field == "file" and isinstance(value, dict):
            if not value.get("content"):
                raise ApiError(422, "file is required and was empty", field="file")


def validate_fixed(data: dict[str, Any], field: str, allowed: list[str]) -> None:
    if field in data and data[field] is not None:
        value = str(data[field])
        if value not in allowed:
            raise ApiError(422, f"{field} must be one of: {', '.join(allowed)}", field=field)


def text_value(data: dict[str, Any], field: str, default: str | None = None) -> str | None:
    raw = data.get(field)
    if raw is None:
        return default
    return str(raw).strip()


def as_whole(value: Any, field: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or value is None:
        raise ApiError(422, f"{field} must be a whole number", field=field)
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        try:
            number = int(value.strip())
        except ValueError as exc:
            raise ApiError(422, f"{field} must be a whole number", field=field) from exc
    else:
        raise ApiError(422, f"{field} must be a whole number", field=field)
    if minimum is not None and number < minimum:
        raise ApiError(422, f"{field} must be {minimum} or more", field=field)
    return number


def as_decimal(value: Any, field: str, *, places: int = 2, minimum: Decimal | None = None) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ApiError(422, f"{field} must be a number", field=field)
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ApiError(422, f"{field} must be a number", field=field) from exc
    if not number.is_finite():
        raise ApiError(422, f"{field} must be a finite number", field=field)
    quant = Decimal(1).scaleb(-places)
    try:
        number = number.quantize(quant, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ApiError(422, f"{field} has too many digits", field=field) from exc
    if minimum is not None and number < minimum:
        raise ApiError(422, f"{field} must be at least {minimum}", field=field)
    return number


def decimal_text(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def as_number(value: Any) -> float:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, str):
        try:
            return float(Decimal(value))
        except Exception:  # noqa: BLE001
            return 0.0
    return float(value or 0)


def as_date(value: Any, field: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    raw = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ApiError(422, f"{field} must be a date in YYYY-MM-DD form", field=field) from exc


def as_datetime(value: Any, field: str) -> datetime:
    raw = str(value or "").strip()
    if len(raw) == 10:
        try:
            parsed = datetime.combine(date.fromisoformat(raw), datetime.min.time())
        except ValueError as exc:
            raise ApiError(422, f"{field} must be an ISO datetime", field=field) from exc
    else:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ApiError(422, f"{field} must be an ISO datetime", field=field) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def require_file(data: dict[str, Any], field: str = "file") -> dict[str, Any]:
    value = data.get(field)
    if not isinstance(value, dict) or not value.get("content"):
        raise ApiError(422, f"{field} is required", field=field)
    declared = value.get("declared_size")
    if declared is not None:
        try:
            if int(declared) != len(value["content"]):
                raise ApiError(422, f"{field} did not arrive whole", field=field)
        except (TypeError, ValueError):
            raise ApiError(422, f"{field} size is not valid", field=field)
    return value
