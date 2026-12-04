"""Declared placeholder connectors.

Stock List integrates with nothing outside its own machine, so no capability
is a placeholder and none stores a placeholder refusal. The mapping exists
because the Factory's acceptance harness reads it.
"""

from __future__ import annotations

from typing import Any, Dict

PLACEHOLDER_CONNECTORS: Dict[str, Any] = {}


def is_declared_refusal(capability_id: str, status_code: int, body: Any) -> bool:
    if capability_id not in PLACEHOLDER_CONNECTORS:
        return False
    if not isinstance(body, dict):
        return False
    return body.get("error_kind") == "unavailable"
