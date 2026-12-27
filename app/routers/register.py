"""The signed-in person's role-specific my-work register."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.auth import Principal, get_principal
from app.services import register_service

router = APIRouter(prefix="/api", tags=["register"])


@router.get("/my-work")
def my_work(principal: Principal = Depends(get_principal)) -> dict:
    return register_service.my_work(principal)
