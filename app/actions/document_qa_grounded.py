"""Document Q&A grounded in uploaded drawings, specs and ITP/safety procedures.

The knowledge block is the Store retrieval surface; when it cannot run in
this deployment, the platform's own grounded retrieval answers from the
documents supplied with the question.  An answer that is not in the uploaded
documents is refused, never invented, and the refusal is recorded.
"""

from __future__ import annotations

from typing import Any, Dict

from app import retrieval
from app.action_support import run_blocks

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "document_qa_grounded"
ENTITY = "document_qa_grounded"
BLOCK_IDS = ("knowledge",)
BLOCK_DEFAULT_ACTIONS = {"knowledge": "ask"}

READS = ["caller.input", "database.vector"]
WRITES = ["caller.output"]
NEVER = []


def _documents(value: Any) -> Any:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip().startswith("["):
        import json
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    record = dict(payload or {})
    inputs = {
        "knowledge": {
            "question": str(record.get("question") or ""),
            "query": str(record.get("question") or ""),
            "documents": _documents(record.get("documents")),
            "corpus": _documents(record.get("documents")),
        }
    }
    outcome = run_blocks(
        CAPABILITY_ID, record, BLOCK_IDS, BLOCK_DEFAULT_ACTIONS, inputs=inputs
    )
    if outcome.get("ok") is not True:
        return outcome
    data = outcome.get("record") or record
    grounded = retrieval.answer(str(data.get("question") or ""), _documents(data.get("documents")))
    data["answer"] = grounded.get("answer")
    data["source_document"] = grounded.get("source_document")
    data["source_page"] = grounded.get("source_page")
    data["refused"] = bool(grounded.get("refused"))
    outcome["grounded"] = grounded
    outcome["record"] = data
    return outcome
