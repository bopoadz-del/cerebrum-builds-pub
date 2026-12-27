"""Inspection request routes: raise, filtered list, read, decide, take back and correct."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import inspections_service

router = APIRouter(prefix="/api", tags=["inspections"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
InspectionStatus = Literal["open", "passed", "refused", "not_required"]
Decision = Literal["passed", "refused"]
InspectionField = Literal["element", "stage"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RaiseInspectionBody(_Model):
    element: RequiredText
    stage: RequiredText


class DecisionBody(_Model):
    decision: Decision
    reason: RequiredText


class TakeBackBody(_Model):
    reason: RequiredText


class CorrectionBody(_Model):
    field: InspectionField
    new_value: RequiredText
    reason: RequiredText


@router.post("/pours/{pour_id}/inspections")
def raise_inspection(pour_id: str, body: RaiseInspectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return inspections_service.raise_inspection(principal, pour_id, body.element, body.stage)


@router.get("/inspections")
def list_inspections(
    pour_id: str | None = Query(default=None),
    element: str | None = Query(default=None),
    status: InspectionStatus | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_principal),
) -> dict:
    return inspections_service.list_inspections(
        principal,
        pour_id=pour_id,
        element=element,
        status=status,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/inspections/{inspection_id}")
def get_inspection(inspection_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return inspections_service.get_inspection(principal, inspection_id)


@router.post("/inspections/{inspection_id}/decision")
def decide_inspection(inspection_id: str, body: DecisionBody, principal: Principal = Depends(get_principal)) -> dict:
    return inspections_service.decide_inspection(principal, inspection_id, body.decision, body.reason)


@router.post("/inspections/{inspection_id}/take-back")
def take_back_inspection(inspection_id: str, body: TakeBackBody, principal: Principal = Depends(get_principal)) -> dict:
    return inspections_service.take_back_inspection(principal, inspection_id, body.reason)


@router.post("/inspections/{inspection_id}/corrections")
def correct_inspection(inspection_id: str, body: CorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return inspections_service.correct_inspection(
        principal,
        inspection_id,
        body.field,
        body.new_value,
        body.reason,
    )
