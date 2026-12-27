"""Cylinder routes: cast set, list, read, record break, mark not tested and corrections."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import cylinders_service

router = APIRouter(prefix="/api", tags=["cylinders"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SetField = Literal[
    "cylinder_count",
    "cast_date",
    "required_strength_mpa",
    "break_ages_days",
    "not_tested_reason",
]
BreakField = Literal["strength_mpa", "break_date"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CastSetBody(_Model):
    cylinder_count: int = Field(ge=1)
    cast_date: date
    required_strength_mpa: float = Field(gt=0, allow_inf_nan=False)
    break_ages_days: list[int]


class BreakBody(_Model):
    cylinder_number: int = Field(ge=1)
    strength_mpa: float = Field(ge=0, allow_inf_nan=False)
    break_date: date


class NotTestedBody(_Model):
    cylinder_number: int = Field(ge=1)
    reason: RequiredText


class SetCorrectionBody(_Model):
    field: SetField
    new_value: RequiredText
    reason: RequiredText
    cylinder_number: int | None = Field(default=None, ge=1)


class BreakCorrectionBody(_Model):
    field: BreakField
    new_value: RequiredText
    reason: RequiredText


@router.post("/pours/{pour_id}/cylinder-sets")
def cast_cylinder_set(pour_id: str, body: CastSetBody, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.cast_cylinder_set(
        principal,
        pour_id,
        body.cylinder_count,
        body.cast_date,
        body.required_strength_mpa,
        body.break_ages_days,
    )


@router.get("/pours/{pour_id}/cylinder-sets")
def list_cylinder_sets(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.list_cylinder_sets(principal, pour_id)


@router.get("/cylinder-sets/{set_id}")
def get_cylinder_set(set_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.get_cylinder_set(principal, set_id)


@router.post("/cylinder-sets/{set_id}/breaks")
def record_break(set_id: str, body: BreakBody, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.record_break(
        principal,
        set_id,
        body.cylinder_number,
        body.strength_mpa,
        body.break_date,
    )


@router.post("/cylinder-sets/{set_id}/not-tested")
def mark_not_tested(set_id: str, body: NotTestedBody, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.mark_not_tested(principal, set_id, body.cylinder_number, body.reason)


@router.post("/cylinder-sets/{set_id}/corrections")
def correct_set(set_id: str, body: SetCorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.correct_set(
        principal,
        set_id,
        body.field,
        body.new_value,
        body.reason,
        body.cylinder_number,
    )


@router.post("/cylinder-breaks/{break_id}/corrections")
def correct_break(break_id: str, body: BreakCorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return cylinders_service.correct_break(
        principal,
        break_id,
        body.field,
        body.new_value,
        body.reason,
    )
