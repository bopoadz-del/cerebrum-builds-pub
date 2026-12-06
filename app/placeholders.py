"""Declared placeholder connectors.

This build declares none: every bound block is vendored and executed in
process. The module exists so a consumer can ask the question and get a
typed answer instead of guessing.
"""

from __future__ import annotations

from typing import Any, Dict

PLACEHOLDER_CONNECTORS: Dict[str, list] = {}


def is_declared_refusal(capability_id: str, status_code: int, body: Any) -> bool:
    return False
