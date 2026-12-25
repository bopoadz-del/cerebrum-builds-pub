"""Serves the Fleet101 single page.

No record is embedded in the HTML: the page starts empty and the signed-in person's records
are fetched by the browser with the access token kept in sessionStorage, so signing out clears
what the last person saw. The CSS and JS assets are inlined into the page from app/static so
the only open page route is GET /.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

_HERE = Path(__file__).resolve().parent
_TEMPLATES = _HERE / "templates"
_STATIC = _HERE / "static"


def render_page() -> str:
    html = (_TEMPLATES / "index.html").read_text(encoding="utf-8")
    css = (_STATIC / "styles.css").read_text(encoding="utf-8")
    js = (_STATIC / "app.js").read_text(encoding="utf-8")
    html = html.replace("/* FLEET101_STYLES */", css)
    html = html.replace("/* FLEET101_SCRIPT */", js)
    return html


@router.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(content=render_page(), status_code=200)
