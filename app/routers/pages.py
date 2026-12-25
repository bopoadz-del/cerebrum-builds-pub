from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.adapters import console_floor_adapter

router = APIRouter()
_STATIC = Path(__file__).resolve().parents[1] / "static"


@router.get("/")
def product_page() -> HTMLResponse:
    html = (_STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html, status_code=200, headers={"Cache-Control": "no-store"})


@router.get("/v1/capabilities")
def capabilities() -> JSONResponse:
    return JSONResponse(console_floor_adapter.capability_descriptor())
