"""Customer and Sydney-metro site records with delivery access notes."""

from __future__ import annotations

import re
from typing import Any, Dict

from app.actions._support import refusal, success

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "customer_site_records"
ENTITY = "customer_site_records"
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}


def _normalise_abn(raw: Any):
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits or None


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    abn = _normalise_abn(data.get("abn"))
    site = {
        "site_address": data.get("site_address"),
        "suburb": data.get("suburb"),
        "delivery_access_notes": data.get("delivery_access_notes"),
    }
    return success(
        CAPABILITY_ID, data,
        abn=abn if abn else data.get("abn"),
        site=site,
        customer_key=(data.get("email") or data.get("phone") or data.get("reference")),
    )
