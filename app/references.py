"""Content-addressed references for the records capabilities produce.

Every response that records something carries a short, stable reference
derived from the values it was given: the same input yields the same
reference (idempotency and trace), a different input yields a different one.
The reference is derived data only -- it is never a substitute for the row
the route persists.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def reference(*parts: Any, prefix: str = "") -> str:
    material = json.dumps(
        [None if part is None else str(part) for part in parts],
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    return "%s-%s" % (prefix, digest) if prefix else digest


__all__ = ["reference"]
