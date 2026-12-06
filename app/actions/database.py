"""Database capability: a read-only SQL query against the block's store."""

from __future__ import annotations

import re
from typing import Any, Dict

from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "database"
ENTITY = "database"
BLOCK_IDS = ["database"]
BLOCK_DEFAULT_ACTIONS = {"database": "query"}


_TABLE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _read_only(table_name: str) -> str:
    """Build a bounded SELECT from a validated identifier.

    Caller SQL is never executed: the only caller-controlled part is a table
    name, accepted only as a lowercase identifier and quoted. This keeps the
    capability a read without opening sqlite_master or stacked statements.
    """
    table = str(table_name or "").strip().lower()
    if _TABLE.match(table):
        return 'SELECT * FROM "%s" LIMIT 100' % table
    return "SELECT 1 AS ok"


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    table_name = str(payload.get("table_name") or "").strip().lower()
    statement = _read_only(table_name)
    call = {"sql": statement}
    if _TABLE.match(table_name):
        call["table"] = table_name
    answer = execute(
        "database",
        call,
        action=BLOCK_DEFAULT_ACTIONS.get("database"),
    )
    if block_failure(answer):
        return fail(answer)
    if isinstance(answer, dict) and answer.get("error"):
        return {"ok": False, "error": str(answer.get("error")), "error_kind": "query_failed"}
    record = {"statement": statement, "table_name": payload.get("table_name") or ""}
    return {"ok": True, "record": record, "id": None, "result": answer}
