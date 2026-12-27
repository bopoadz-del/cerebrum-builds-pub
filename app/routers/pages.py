"""Open page route serving the single responsive HTML product page."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["pages"])

_PAGE = Path(__file__).resolve().parent.parent / "templates" / "index.html"


@router.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html = _PAGE.read_text(encoding="utf-8")
    return HTMLResponse(content=html)
