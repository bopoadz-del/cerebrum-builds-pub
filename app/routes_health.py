"""Health route: healthy only when the product store answers."""

from __future__ import annotations

from fastapi import APIRouter

from app import db

router = APIRouter()


@router.get("/health")
def health():
    ok = db.health_probe()
    return {"status": "healthy" if ok else "unhealthy", "database": ok, "service": "HireDesk"}
