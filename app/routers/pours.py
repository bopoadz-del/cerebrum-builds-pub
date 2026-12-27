"""Pour routes: creation, listing, reading, stages, call-off, closure, deletion and corrections."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import pours_service

router = APIRouter(prefix="/api/pours", tags=["pours"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PourStage = Literal[
    "planned",
    "inspection_requested",
    "inspection_passed",
    "placed",
    "curing",
    "formwork_removed",
    "closed",
    "called_off",
]
PourField = Literal[
    "reference",
    "element",
    "location",
    "mix",
    "planned_date",
    "placed_at",
    "called_off_reason",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CreatePourBody(_Model):
    reference: RequiredText
    element: RequiredText
    location: RequiredText
    mix: RequiredText
    planned_date: date


class PlacementBody(_Model):
    placed_at: datetime


class CallOffBody(_Model):
    reason: RequiredText


class CorrectionBody(_Model):
    field: PourField
    new_value: RequiredText
    reason: RequiredText


@router.post("")
def create_pour(body: CreatePourBody, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.create_pour(
        principal,
        body.reference,
        body.element,
        body.location,
        body.mix,
        body.planned_date,
    )


@router.get("")
def list_pours(
    reference: str | None = Query(default=None),
    element: str | None = Query(default=None),
    state: PourStage | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_principal),
) -> dict:
    return pours_service.list_pours(
        principal,
        reference=reference,
        element=element,
        state=state,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/{pour_id}")
def get_pour(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.get_pour(principal, pour_id)


@router.post("/{pour_id}/placement")
def place_concrete(pour_id: str, body: PlacementBody, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.place_concrete(principal, pour_id, body.placed_at)


@router.post("/{pour_id}/curing")
def start_curing(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.start_curing(principal, pour_id)


@router.post("/{pour_id}/call-off")
def call_off(pour_id: str, body: CallOffBody, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.call_off(principal, pour_id, body.reason)


@router.post("/{pour_id}/close")
def close_pour(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.close_pour(principal, pour_id)


@router.delete("/{pour_id}")
def delete_pour(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.delete_pour(principal, pour_id)


@router.post("/{pour_id}/corrections")
def correct_pour(pour_id: str, body: CorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return pours_service.correct_pour(
        principal,
        pour_id,
        body.field,
        body.new_value,
        body.reason,
    )
