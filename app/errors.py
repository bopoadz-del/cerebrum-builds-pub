"""Domain errors of HireDesk and the HTTP answer each one gets."""

from __future__ import annotations


class AppError(Exception):
    """A refusal the caller is told about: the status code, the words and the field it names."""

    status = 400

    def __init__(self, detail: str, *, status: int | None = None, field: str | None = None):
        super().__init__(detail)
        self.detail = detail
        if status is not None:
            self.status = status
        self.field = field

    def body(self) -> dict:
        out: dict = {"detail": self.detail}
        if self.field:
            out["field"] = self.field
        return out


class NotSignedIn(AppError):
    status = 401


class Forbidden(AppError):
    status = 403


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class Invalid(AppError):
    status = 422


class SettingMissing(AppError):
    """A deploy setting the product needs is missing, empty or malformed. Names the setting, never a figure."""

    status = 503


class StoreUnavailable(AppError):
    status = 503
