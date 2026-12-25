from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import read_payload, require_fields
from app.roles import require_role
from app.security import current_user
from app.services import qa_service

router = APIRouter()


@router.post("/qa/ask")
async def ask_question(request: Request):
    user = current_user(request)
    require_role(user, "office_manager", "reporting_manager")
    data = await read_payload(request)
    require_fields(data, ["question"])
    return qa_service.ask(user, data)
