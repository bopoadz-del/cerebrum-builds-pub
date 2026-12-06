"""Scoped configuration resolver over config records.

A config record is shaped ``{"block", "key", "value", "scope"}`` -- exactly
the row the HTTP route persists in the ``config`` entity.  Configuration is
layered, and the narrowest scope wins:

    SCOPE_PRECEDENCE = ("platform", "tenant", "block")

so a ``block`` level override beats a ``tenant`` override, which beats the
``platform`` default.  A read happens *at* a scope: the answer is the highest
precedence layer at or below the requested scope, and a layer that sits above
the requested scope (a ``block`` override read at ``tenant`` level) is never
allowed to win.

Nothing in this module touches the store, the routes or the network.  The
functions take the records a caller already has and resolve them, which keeps
the layering pure and testable and keeps persistence where the contract puts
it -- in the route.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: Broadest first, narrowest (and therefore highest precedence) last.
SCOPE_PRECEDENCE: Tuple[str, ...] = ("platform", "tenant", "block")

#: The layer the block's own in-process answer is filed under.  It is the
#: built-in default: every scope can read it, and any stored record at
#: ``tenant`` or ``block`` scope overrides it.
DEFAULT_LAYER = SCOPE_PRECEDENCE[0]


class ScopeError(ValueError):
    """Raised when a scope is not one of ``SCOPE_PRECEDENCE``."""


def rank(scope: Any) -> int:
    """Precedence index of ``scope``.

    ``platform`` -> 0, ``tenant`` -> 1, ``block`` -> 2.  Anything else,
    including ``None`` and the empty string, is not a scope this product
    knows and returns ``-1``; callers that need a hard refusal use
    :func:`known_scope` / :func:`resolve` and get :class:`ScopeError`.
    """

    if isinstance(scope, str):
        name = scope.strip().lower()
        if name in SCOPE_PRECEDENCE:
            return SCOPE_PRECEDENCE.index(name)
    return -1


def known_scope(scope: Any) -> str:
    """Return the canonical name of a real scope, or raise :class:`ScopeError`."""

    index = rank(scope)
    if index < 0:
        raise ScopeError(
            "unknown scope: %r (expected one of %s)"
            % (scope, ", ".join(SCOPE_PRECEDENCE))
        )
    return SCOPE_PRECEDENCE[index]


def _reject_constant(token: str) -> Any:
    raise ValueError("not a JSON value: %s" % token)


def normalise_value(raw: Any) -> Any:
    """Return the value a stored string denotes.

    Config values arrive as text from the request (``"1024"``, ``"true"``,
    ``'{"a": 1}'``) but mean what their JSON form says.  A string that parses
    as a JSON object, array, number, boolean or null is returned parsed; any
    other string is returned unchanged, so ``"kimi-k2"`` stays a string.
    ``None`` stays ``None``.
    """

    if raw is None or not isinstance(raw, str):
        return raw
    try:
        parsed = json.loads(raw, parse_constant=_reject_constant)
    except (TypeError, ValueError):
        return raw
    if parsed is None or isinstance(parsed, (dict, list, bool, int, float)):
        return parsed
    return raw


def record_scope(record: Dict[str, Any]) -> str:
    """Canonical scope of a record, or ``""`` when the record names none we know."""

    index = rank((record or {}).get("scope"))
    return SCOPE_PRECEDENCE[index] if index >= 0 else ""


def record_id(record: Dict[str, Any]) -> Optional[Any]:
    """The caller's handle for a record: a stored row's id, else ``None``."""

    record = record or {}
    for name in ("id", "record_id"):
        if name in record and record.get(name) is not None:
            return record.get(name)
    return None


def _as_records(records: Optional[Iterable[Any]]) -> List[Any]:
    """Materialise the records once so an iterator is not drained mid-resolve."""

    if isinstance(records, list):
        return records
    return list(records or ())


def _matches(record: Dict[str, Any], block: str, key: str) -> bool:
    return (
        str(record.get("block") or "") == block
        and str(record.get("key") or "") == key
    )


def layers_for(
    records: Optional[Iterable[Any]], block: str, key: str
) -> Dict[str, Dict[str, Any]]:
    """Winning record per scope for one ``(block, key)`` pair.

    Records for other blocks or keys are ignored, as are records naming a
    scope this product does not know.  When a scope carries more than one
    record the last one wins, so appending a newer override shadows the older.
    """

    winners: Dict[str, Dict[str, Any]] = {}
    for record in records or ():
        if not isinstance(record, dict):
            continue
        if not _matches(record, block, key):
            continue
        scope = record_scope(record)
        if not scope:
            continue
        winners[scope] = record
    return winners


def resolve(
    records: Optional[Iterable[Any]], block: Any, key: Any, scope: Any = "block"
) -> Dict[str, Any]:
    """Resolve one key of one block as seen from ``scope``.

    ``effective_value``/``effective_scope`` are the winning layer at or below
    ``scope``; ``layers`` lists every visible layer broadest first;
    ``overridden`` lists the visible scopes the winner shadowed; ``found`` is
    false when no layer in reach sets the key.
    """

    requested = known_scope(scope)
    records = _as_records(records)
    block_name = "" if block is None else str(block)
    key_name = "" if key is None else str(key)
    winners = layers_for(records, block_name, key_name)
    visible = [
        name
        for name in SCOPE_PRECEDENCE
        if rank(name) <= rank(requested) and name in winners
    ]
    layers: List[Dict[str, Any]] = [
        {
            "scope": name,
            "value": normalise_value(winners[name].get("value")),
            "record_id": record_id(winners[name]),
        }
        for name in visible
    ]
    effective_scope = visible[-1] if visible else None
    return {
        "block": block_name,
        "key": key_name,
        "requested_scope": requested,
        "effective_value": layers[-1]["value"] if layers else None,
        "effective_scope": effective_scope,
        "layers": layers,
        "overridden": visible[:-1],
        "found": effective_scope is not None,
    }


def summarise(records: Optional[Iterable[Any]]) -> List[Dict[str, Any]]:
    """Every ``(block, key)`` in ``records`` resolved at ``block`` scope.

    This is the effective configuration of the tenant: one resolved entry per
    pair, ordered by block then key, so a caller can render the whole tree
    without re-deriving the precedence rules.
    """

    records = _as_records(records)
    pairs: List[Tuple[str, str]] = []
    seen = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        block = str(record.get("block") or "")
        key = str(record.get("key") or "")
        if not block or not key or (block, key) in seen:
            continue
        seen.add((block, key))
        pairs.append((block, key))
    return [resolve(records, block, key, SCOPE_PRECEDENCE[-1]) for block, key in sorted(pairs)]
