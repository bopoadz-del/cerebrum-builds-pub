"""local_stock_store: keep the item list on the shop's own machine.

The item is written as JSON through the Store's local_drive block, inside the
configured drive root, and read straight back so a successful answer means the
file is really there. No external database, cloud service or outside system is
touched.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app import stock
from app.dispatch import BLOCK_DEFAULT_ACTIONS, execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "local_stock_store"
ENTITY = "local_stock_store"
BLOCK_IDS: list = ["local_drive"]
BLOCK_DEFAULT_ACTIONS: Dict[str, Any] = {"local_drive": BLOCK_DEFAULT_ACTIONS["local_drive"]}
SCHEMA = "retail.stock.v1"

SCOPE = {
    "reads": ["caller input", "local_drive file local.read", "process env"],
    "writes": ["caller output", "local_drive file local.write", "route-persisted local_stock_store record"],
    "never": ["file escape_root", "network calls", "cloud storage"],
}

# The shop's snapshot file is one resource: a write and its verification hold
# this lock so two requests cannot interleave a write with another's read.
_FILE_LOCK = threading.Lock()


def _refuse(result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": False,
        "error": str(result.get("error") or "local_drive refused the request"),
        "error_code": "block_refused",
        "block": "local_drive",
    }


def handle(
    payload: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    data = dict(payload or {})
    # The route resolves the tenant from the authenticated principal. The
    # snapshot lives under that tenant's own directory, so one tenant's item
    # named "widget" can never overwrite another tenant's snapshot.
    tenant_id = str((context or {}).get("tenant_id") or "local")
    try:
        item = stock.parse_item(data)
    except stock.ValidationError as exc:
        return {"ok": False, "error": str(exc), "error_code": "invalid_input"}

    relative = "tenants/%s/stock_items/%s.json" % (
        stock.file_slug(tenant_id),
        stock.file_slug(item["name"]),
    )
    snapshot = {
        "name": item["name"],
        "quantity": item["quantity"],
        "reorder_level": item["reorder_level"],
        "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "capability": CAPABILITY_ID,
    }
    content = json.dumps(snapshot, sort_keys=True, indent=2)

    with _FILE_LOCK:
        written = execute(
            "local_drive",
            {"input": snapshot},
            action="write",
            params={"file_path": relative, "content": content},
        )
        if written.get("status") in ("error", "failed") or written.get("error"):
            return _refuse(written)

        read_back = execute(
            "local_drive",
            {"input": {}},
            action="read",
            params={"file_path": relative},
        )
        if read_back.get("status") in ("error", "failed") or read_back.get("error"):
            return _refuse(read_back)
    observed = str(read_back.get("content") or "")
    if observed != content:
        try:
            parsed = json.loads(observed)
        except (TypeError, ValueError):
            parsed = {}
        if not (
            isinstance(parsed, dict)
            and parsed.get("name") == item["name"]
            and parsed.get("quantity") == item["quantity"]
            and parsed.get("reorder_level") == item["reorder_level"]
        ):
            return {
                "ok": False,
                "error": "the file was written but did not read back with the item's values",
                "error_code": "write_verification_failed",
                "block": "local_drive",
            }

    return {
        "ok": True,
        "action": "persist_local",
        "record": {
            "name": item["name"],
            "quantity": item["quantity"],
            "reorder_level": item["reorder_level"],
        },
        "id": None,
        "file_path": relative,
        "bytes_written": written.get("bytes_written", len(content)),
    }
