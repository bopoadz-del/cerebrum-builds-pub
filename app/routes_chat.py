"""Answers a staff question from the caller's own shop records with citations,
uses money.py arithmetic, and never invents a nearest answer."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends

from app import chat_answer, db, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


@router.post("/api/chat/ask")
def ask(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "chat.ask")
    question = security.required_text(payload, "question")
    database = db.get_db()
    result = chat_answer.answer_question(database, shop_id, question)
    return {
        "answer": result["answer"],
        "citations": result["citations"],
        "known": bool(result["known"]),
    }
