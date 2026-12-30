"""Serves the HTML desk, its JavaScript and CSS without a sign-in but with no data."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

router = APIRouter()
_BASE = Path(__file__).resolve().parent


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@router.get("/", response_class=HTMLResponse)
def index():
    html = _read_text(_BASE / "templates" / "index.html")
    return HTMLResponse(content=html, media_type="text/html; charset=utf-8")


@router.get("/assets/app.js")
def app_js():
    content = _read_text(_BASE / "static" / "app.js")
    return Response(content=content, media_type="application/javascript; charset=utf-8")


@router.get("/assets/styles.css")
def styles_css():
    content = _read_text(_BASE / "static" / "styles.css")
    return Response(content=content, media_type="text/css; charset=utf-8")
