"""Formwork removal routes: request, list, read, decide, take back, complete and correct."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import removals_service

router = APIRouter(prefix="/api", tags=["removals"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Decision = Literal["approved", "refused"]
RemovalField = Literal["reason"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RaiseRemovalBody(_Model):
    element: RequiredText
    reason: RequiredText


class DecisionBody(_Model):
    decision: Decision
    reason: RequiredText
    element: RequiredText


class TakeBackBody(_Model):
    reason: RequiredText


class CompleteBody(_Model):
    removed_at: datetime


class CorrectionBody(_Model):
    field: RemovalField
    new_value: RequiredText
    reason: RequiredText


@router.post("/pours/{pour_id}/removal-requests")
def raise_removal(pour_id: str, body: RaiseRemovalBody, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.raise_removal(principal, pour_id, body.element, body.reason)


@router.get("/pours/{pour_id}/removal-requests")
def list_removals(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.list_removals(principal, pour_id)


@router.get("/removal-requests/{removal_id}")
def get_removal(removal_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.get_removal(principal, removal_id)


@router.post("/removal-requests/{removal_id}/decision")
def decide_removal(removal_id: str, body: DecisionBody, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.decide_removal(
        principal,
        removal_id,
        body.decision,
        body.reason,
        body.element,
    )


@router.post("/removal-requests/{removal_id}/take-back")
def take_back_removal(removal_id: str, body: TakeBackBody, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.take_back_removal(principal, removal_id, body.reason)


@router.post("/removal-requests/{removal_id}/complete")
def complete_removal(removal_id: str, body: CompleteBody, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.complete_removal(principal, removal_id, body.removed_at)


@router.post("/removal-requests/{removal_id}/corrections")
def correct_removal(removal_id: str, body: CorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return removals_service.correct_removal(
        principal,
        removal_id,
        body.field,
        body.new_value,
        body.reason,
    )
