"""The records question box: answers from the signed-in team's own records with citations or says it does not know."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from .. import db as dbmod
from ..errors import require_fields, require_text
from ..security import Context, get_context
from ..services import assistant_service

router = APIRouter()


@router.post("/api/assistant/ask")
def ask(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_context)) -> dict[str, Any]:
    require_fields(body, ("question",))
    question = require_text(body.get("question"), "question")
    db = dbmod.ensure_initialized()
    return assistant_service.answer_question(db, ctx, question)
