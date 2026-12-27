"""Ask CON101 route."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import ask_service

router = APIRouter(prefix="/api", tags=["ask"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class AskBody(_Model):
    question: RequiredText


@router.post("/ask")
def ask(body: AskBody, principal: Principal = Depends(get_principal)) -> dict:
    return ask_service.ask(principal, body.question)
