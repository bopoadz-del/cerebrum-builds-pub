"""Config capability: read or write a block's layered runtime configuration.

Configuration is not a flat key/value bag: the same key can be set at
``platform``, ``tenant`` and ``block`` scope, and the narrowest scope wins.
This handler owns the *decision* (which action the record's own fields ask
for, which scope answers a read) while the locked ``config`` block supplies
the values and the HTTP route owns persistence -- nothing here writes.

The action follows the record: ``key`` + ``value`` is a ``set``, ``key`` alone
is a ``get``, neither is ``get_all``.  A ``get`` also answers *what the
effective value is from the requested scope*, and a ``get_all`` answers the
effective configuration of the whole tree, both by resolving the config
records the caller carries in ``records`` (the stored rows the route or the
UI already listed) against the block's own built-in defaults.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from app import config_scope
from app.actions._common import block_failure, fail
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "config"
ENTITY = "config"
BLOCK_IDS = ["config"]
BLOCK_DEFAULT_ACTIONS = {"config": "get"}

#: Broadest first; the last entry is the narrowest and highest precedence.
SCOPE_PRECEDENCE = config_scope.SCOPE_PRECEDENCE

#: The scope a resolved answer falls back to when the caller names none.
DEFAULT_SCOPE = config_scope.DEFAULT_LAYER


def _stored_records(payload: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The config rows the caller supplied, or ``None`` when it supplied none."""

    raw = payload.get("records")
    if not isinstance(raw, list):
        return None
    return [row for row in raw if isinstance(row, dict)]


def _default_layers(
    answer: Any, block: str, key: str, action: str
) -> List[Dict[str, Any]]:
    """The block's own answer, filed as the built-in default layer.

    The config block answers a ``get`` with the block's flat key/value map and
    a ``get_all`` with the map of every block it holds.  Those values are the
    defaults this product ships with, so they enter the resolver at the
    broadest scope: any stored ``tenant`` or ``block`` record overrides them.
    """

    rows: List[Dict[str, Any]] = []

    def row(name: str, item: str, value: Any) -> Dict[str, Any]:
        return {
            "block": name,
            "key": item,
            "value": value,
            "scope": DEFAULT_SCOPE,
            "record_id": None,
        }

    if not isinstance(answer, dict):
        return rows

    if action == "get":
        if key and key in answer:
            rows.append(row(block, key, answer[key]))
        return rows

    for name, values in answer.items():
        if isinstance(values, dict):
            for item, value in values.items():
                rows.append(row(str(name), str(item), value))
        else:
            rows.append(row(block, str(name), values))
    return rows


def _scope_answer(
    answer: Any, block: str, key: str, scope: str, action: str, records
) -> Dict[str, Any]:
    """Resolve one key from ``scope``.

    Stored records win when the caller supplied them, because those are the
    rows this tenant actually persisted; with none supplied the only layer we
    can see is the block's own default, so the answer says exactly that.
    """

    if records is None:
        return config_scope.resolve(
            _default_layers(answer, block, key, action), block, key, scope
        )
    return config_scope.resolve(records, block, key, scope)


def _serialise_value(value: Any) -> str:
    """The DB-safe form of the request's value: always a string the route stores."""

    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, default=str)


def handle(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    block = str(payload.get("block") or "platform")
    key = str(payload.get("key") or "")
    value = payload.get("value")
    scope = str(payload.get("scope") or DEFAULT_SCOPE)
    records = _stored_records(payload)

    if key and value not in (None, ""):
        action = "set"
        block_input: Dict[str, Any] = {
            "block": block,
            "key": key,
            "value": value,
            "scope": scope,
        }
    elif key:
        action = "get"
        block_input = {"block": block, "key": key, "scope": scope}
    else:
        action = "get_all"
        block_input = {"block": block, "scope": scope}

    answer = execute("config", block_input, action=action)
    if block_failure(answer):
        return fail(answer)

    # The config record's fingerprint: the operator uses it to tell one
    # accepted configuration revision from another without diffing values.
    digest = hashlib.sha256(
        json.dumps(
            {
                "action": action,
                "block": block,
                "key": key,
                "value": "" if value is None else value,
                "scope": scope,
                "config": answer,
            },
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    result: Dict[str, Any] = {
        "block": block,
        "key": key,
        "value": value if value is not None else "",
        "scope": scope,
        "action": action,
        "config": answer,
        "digest": digest,
        "key_namespace": key.split(".", 1)[0],
        "value_type": type(value).__name__ if value is not None else "unset",
        "scope_rank": config_scope.rank(scope) + 1,
        "scope_precedence": list(SCOPE_PRECEDENCE),
        "config_size": len(answer) if isinstance(answer, (dict, list)) else 0,
    }

    if action == "get":
        # What the requested scope actually ends up with, and which layers it
        # had to look through to get there.
        scoped = _scope_answer(answer, block, key, scope, action, records)
        result["scoped"] = scoped
        result["effective_value"] = scoped["effective_value"]
        result["effective_scope"] = scoped["effective_scope"]
    elif action == "get_all":
        # The effective configuration across the tenant: the block's defaults
        # overlaid with every stored record the caller carried in.
        combined = _default_layers(answer, block, key, action) + list(records or [])
        result["summary"] = config_scope.summarise(combined)
        result["summary_size"] = len(result["summary"])

    record = {
        "block": block,
        "key": key,
        "value": _serialise_value(value),
        "scope": scope,
    }
    return {"ok": True, "record": record, "id": None, "result": result, "digest": digest}


def list_view(
    records: List[Dict[str, Any]], filters: Dict[str, Any] | None = None
) -> Dict[str, Any]:
    """Read view over stored config records: the effective value per key.

    The route lists the tenant's ``config`` rows and passes them here, so an
    operator sees what each ``(block, key)`` actually resolves to (the
    narrowest scope wins) without re-deriving the precedence rules in the
    client. The same resolver is used by :func:`handle`, at request scope.
    """

    rows = [row for row in (records or []) if isinstance(row, dict)]
    return {
        "effective": config_scope.summarise(rows),
        "filtered_by": dict(filters or {}),
        "scope_precedence": list(SCOPE_PRECEDENCE),
    }
