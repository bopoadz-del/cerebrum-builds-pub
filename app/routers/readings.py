"""Temperature reading routes: record, ordered list and correction."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import readings_service

router = APIRouter(prefix="/api", tags=["readings"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ReadingField = Literal["taken_at", "point", "concrete_temp_c", "ambient_temp_c"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RecordReadingBody(_Model):
    taken_at: datetime
    point: RequiredText
    concrete_temp_c: float = Field(allow_inf_nan=False)
    ambient_temp_c: float = Field(allow_inf_nan=False)


class CorrectionBody(_Model):
    field: ReadingField
    new_value: RequiredText
    reason: RequiredText


@router.post("/pours/{pour_id}/temperature-readings")
def record_reading(pour_id: str, body: RecordReadingBody, principal: Principal = Depends(get_principal)) -> dict:
    return readings_service.record_reading(
        principal,
        pour_id,
        body.taken_at,
        body.point,
        body.concrete_temp_c,
        body.ambient_temp_c,
    )


@router.get("/pours/{pour_id}/temperature-readings")
def list_readings(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return readings_service.list_readings(principal, pour_id)


@router.post("/temperature-readings/{reading_id}/corrections")
def correct_reading(reading_id: str, body: CorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return readings_service.correct_reading(
        principal,
        reading_id,
        body.field,
        body.new_value,
        body.reason,
    )
