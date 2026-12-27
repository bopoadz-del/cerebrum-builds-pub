"""Open health route that probes the product store on every call."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.integrations import database_adapter

router = APIRouter(tags=["health"])


@router.get("/api/health")
def health() -> JSONResponse:
    ok = database_adapter.health()
    if ok:
        return JSONResponse(status_code=200, content={"status": "healthy", "database": True})
    return JSONResponse(status_code=503, content={"status": "unhealthy", "database": False})
