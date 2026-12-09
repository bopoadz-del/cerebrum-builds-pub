"""Per-contractor access tokens for the field view.

A contractor's phone presents a token that names exactly one contractor, so
the field view can scope the jobs to that person instead of trusting a
``contractor_id`` a caller supplied. Tokens come from the deploy environment
only -- ``CONTRACTOR_TOKENS`` as comma-separated ``token:contractor_id``
pairs. No token is baked into the image, and a token that is not listed
resolves to nothing (the caller is refused rather than shown a default).
"""

from __future__ import annotations

import os
import re
from typing import Optional

_TOKEN_ID = re.compile(r"[A-Za-z0-9._:-]{1,256}")


def _pairs() -> dict:
    out: dict = {}
    for pair in (os.getenv("CONTRACTOR_TOKENS") or "").split(","):
        token, _, contractor_id = pair.strip().partition(":")
        token = token.strip()
        contractor_id = contractor_id.strip()
        if token and contractor_id:
            out[token] = contractor_id
    return out


def contractor_for(token: Optional[str]) -> Optional[str]:
    """The contractor a presented token belongs to, or None."""
    value = str(token or "").strip()
    if not value or not _TOKEN_ID.fullmatch(value):
        return None
    return _pairs().get(value)


__all__ = ["contractor_for"]
