"""Shared block-binding flow for every capability handler.

The rule is the factory's: a handler constructs its block inputs from the
domain record, passes the action as a keyword, invokes EVERY id it declares,
and fails closed (ok=false) when a block refuses.  A block that cannot run
in this deployment (a connector with no credentials, a parser with no file)
is reported in ``blocks_unavailable`` -- the record itself is still the
route's to persist.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app import dispatch
from app.block_inputs import prepare_block_input


def _is_refusal(answer: Any) -> bool:
    if not isinstance(answer, dict):
        return False
    if answer.get("error_kind") == "unavailable":
        return False
    return answer.get("status") == "error" or answer.get("ok") is False


def run_blocks(
    capability_id: str,
    record: Dict[str, Any],
    block_ids: Sequence[str],
    defaults: Dict[str, Optional[str]],
    inputs: Optional[Dict[str, Dict[str, Any]]] = None,
    transform: Optional[Callable[[str, Dict[str, Any], Any], Any]] = None,
) -> Dict[str, Any]:
    data = dict(record or {})
    results: Dict[str, Any] = {}
    unavailable: Dict[str, str] = {}
    for block_id in block_ids:
        payload = (
            inputs[block_id]
            if inputs and block_id in inputs
            else prepare_block_input(block_id, data)
        )
        try:
            answer = dispatch.execute(block_id, payload, action=defaults.get(block_id))
        except Exception as exc:  # a block that cannot run here is a declared gap
            unavailable[block_id] = "%s: %s" % (type(exc).__name__, exc)
            continue
        if _is_refusal(answer):
            return {
                "ok": False,
                "capability_id": capability_id,
                "error": "%s refused the record: %s" % (block_id, str(answer)[:300]),
                "blocks": results,
            }
        results[block_id] = answer
        if transform is not None:
            transform(block_id, data, answer)
    out: Dict[str, Any] = {
        "ok": True,
        "capability_id": capability_id,
        "record": data,
        "blocks": results,
    }
    if unavailable:
        out["blocks_unavailable"] = unavailable
    return out


def block_inputs(record: Dict[str, Any], **per_block: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    base = {block_id: prepare_block_input(block_id, record) for block_id in per_block}
    for block_id, extra in per_block.items():
        base[block_id].update(extra)
    return base
