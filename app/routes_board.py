"""Serves today's counter board for the signed-in shop using app/board.py and
app/clock.py, with shop-local today not supplied by the caller."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app import board, db, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


@router.get("/api/board")
def get_board(user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "board.read")
    database = db.get_db()
    return board.board_data(database, shop_id)
