"""Domain-neutral block input construction.

Every capability handler builds the input its bound blocks need from the
domain record; it never asks the caller for block-specific keys (topic,
sql, table, team_id, channel, steps).  This module owns that construction
and the declared default action per block (read from each block.json,
else the default its code declares).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

_ROOT = Path(__file__).resolve().parents[1]
_BLOCKS = _ROOT / "vendor" / "blocks"

#: Defaults declared by the block contract (block.json inputs[action]).
BLOCK_DEFAULT_ACTIONS: Dict[str, Optional[str]] = {
    "audit": "log",
    "billing": "record_usage",
    "bim": "index_folder",
    "bim_extractor": None,
    "boq_processor": None,
    "code": None,
    "construction": None,
    "construction_advisor": None,
    "construction_v2": None,
    "dashboard": "render",
    "database": "query",
    "drawing_qto": None,
    "email": "send",
    "formula_executor": None,
    "historical_benchmark": None,
    "image": None,
    "jetson_gateway": None,
    "knowledge": "ask",
    "learning_engine": None,
    "local_drive": None,
    "microsoft_365": None,
    "notification": "send",
    "ocr": None,
    "pdf": None,
    "primavera_parser": None,
    "project_reasoner": None,
    "recommendation_template": None,
    "smart_orchestrator": None,
    "spec_analyzer": None,
    "storage": "store",
    "sympy_reasoning": None,
    "team": "create_team",
}


def default_block_action(block_id: str) -> Optional[str]:
    """The action dispatch supplies when the handler passes none."""
    if block_id in BLOCK_DEFAULT_ACTIONS:
        return BLOCK_DEFAULT_ACTIONS[block_id]
    manifest = _BLOCKS / block_id / "block.json"
    try:
        declared = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for item in declared.get("inputs") or []:
        if isinstance(item, dict) and item.get("name") == "action":
            return item.get("default")
    return None


def scalar_payload(record: Dict[str, Any]) -> Dict[str, Any]:
    """The domain scalars a block receives as its record payload."""
    out: Dict[str, Any] = {}
    for key, value in (record or {}).items():
        if key in {"permissions", "context", "tenant_id", "organisation_id"}:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[str(key)] = value
        else:
            out[str(key)] = json.dumps(value, sort_keys=True, default=str)
    return out


def _as_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(fallback)


def prepare_block_input(block_id: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """Construct the block's own input from the domain record.

    The envelope shape is per block: the database block reads a table /
    filters pair, knowledge reads a question and documents, storage reads
    file content, and so on.  None of these keys is ever demanded of the
    caller -- they are synthesized here from whatever the record carries.
    """
    data = scalar_payload(record)
    summary = str(
        record.get("title")
        or record.get("name")
        or record.get("description")
        or record.get("question")
        or record.get("subject")
        or record.get("reference")
        or block_id
    )

    if block_id == "database":
        return {
            "sql": "SELECT 1 AS ok",
            "table": str(record.get("entity") or record.get("table") or "records"),
            "params": [],
        }
    if block_id == "knowledge":
        return {
            "question": str(record.get("question") or record.get("query") or summary),
            "query": str(record.get("question") or record.get("query") or summary),
            "documents": record.get("documents") or [],
            "corpus": record.get("corpus") or [],
        }
    if block_id == "storage":
        return {
            "content": str(record.get("content") or record.get("text") or summary),
            "filename": str(record.get("filename") or record.get("name") or "record.txt"),
            "metadata": data,
        }
    if block_id == "team":
        slug = "".join(
            ch if ch.isalnum() else "-"
            for ch in str(record.get("organisation") or record.get("name") or "site-team").lower()
        ).strip("-") or "site-team"
        return {
            "user_id": str(record.get("email") or record.get("user_id") or "operator"),
            "name": str(record.get("name") or record.get("organisation") or "Site team"),
            "slug": slug,
        }
    if block_id == "audit":
        return {
            "event": str(record.get("action") or record.get("event") or "change"),
            "action_name": str(record.get("action") or record.get("event") or "change"),
            "principal_id": str(record.get("actor") or record.get("principal_id") or "operator"),
            "resource_type": str(record.get("entity") or record.get("resource_type") or "record"),
            "resource_id": str(record.get("reference") or record.get("resource_id") or ""),
            "details": data,
        }
    if block_id == "notification":
        return {
            "channel": str(record.get("channel") or "email"),
            "to": str(record.get("recipient") or record.get("to") or record.get("email") or ""),
            "recipient": str(record.get("recipient") or record.get("to") or record.get("email") or ""),
            "subject": str(record.get("subject") or summary),
            "message": str(record.get("message") or record.get("body") or summary),
        }
    if block_id == "email":
        return {
            "to": str(record.get("recipient") or record.get("to") or record.get("email") or ""),
            "subject": str(record.get("subject") or summary),
            "body": str(record.get("message") or record.get("body") or summary),
        }
    if block_id == "billing":
        return {
            "metric": str(record.get("metric") or "record"),
            "quantity": _as_int(record.get("quantity") or record.get("usage"), 1),
            "account_id": str(record.get("account_id") or "local"),
        }
    if block_id == "dashboard":
        return {
            "widgets": record.get("widgets") or [],
            "title": str(record.get("title") or summary),
        }
    if block_id in {"bim", "bim_extractor"}:
        return {
            "file_path": str(record.get("file_path") or record.get("path") or ""),
            "ifc_path": str(record.get("ifc_path") or record.get("file_path") or ""),
            "input": str(record.get("content") or ""),
        }
    if block_id in {"pdf", "ocr", "image"}:
        return {
            "file_path": str(record.get("file_path") or record.get("path") or ""),
            "content": str(record.get("content") or ""),
        }
    return {"record": data, "payload": data, "input": data}


def event_bus_step(record: Dict[str, Any]) -> Dict[str, Any]:
    """A prepared event_bus workflow child (topic/payload/message/channel/tool)."""
    summary = str(
        record.get("title")
        or record.get("name")
        or record.get("subject")
        or record.get("reference")
        or "record changed"
    )
    return {
        "block": "event_bus",
        "action": "publish",
        "input": {
            "topic": str(record.get("event") or record.get("topic") or "record.changed"),
            "payload": scalar_payload(record),
            "message": summary,
            "channel": "mcp",
            "tool": "event_bus",
        },
    }
