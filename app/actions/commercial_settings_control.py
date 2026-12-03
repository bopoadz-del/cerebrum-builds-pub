"""Commercial settings registry (config block).

SCOPE
READS:  caller input for a write; for a read, the settings record the route
        resolves for the contract (never the values the caller sent).
WRITES: caller output only (the HTTP route persists the settings record).
NEVER:  assumed rates, hardcoded percentages, store writes from the handler.

A write stores one per-contract settings version. A read answers with the
stored version for that contract -- the request's own numbers are not a
source of truth for a read.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict

from app import rates
from app.actions._support import block_failed, boolean, number, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "commercial_settings_control"
ENTITY = "commercial_settings_control"
BLOCK_IDS = ["config"]
BLOCK_DEFAULT_ACTIONS = {"config": BLOCK_DEFAULT_ACTIONS.get("config")}

SETTING_KEYS = (
    "retention_percentage",
    "retention_cap",
    "retention_release_trigger",
    "retention_half_release_fraction",
    "delay_damages_rate",
    "delay_damages_cap",
    "delay_damages_grace_days",
    "vat_enabled",
    "vat_rate",
)

# Money-scaling rates this capability owns. They are validated as rates
# (numeric, non-negative; the contract's 0..1 bound where the spec declares
# one) and declared under their stable names so every money path resolves
# them through app.money_settings.rate(<same name>).
RATE_SETTING_KEYS = (
    rates.RETENTION_PERCENTAGE,
    rates.RETENTION_HALF_RELEASE_FRACTION,
)

# The last settings version this process wrote per contract. The route also
# supplies the stored row under payload["settings"]; this keeps a direct
# read after a write faithful even when the handler is called on its own.
_WRITTEN: Dict[tuple, Dict[str, Any]] = {}


def _release_policy(trigger: str, half_fraction: float) -> Dict[str, Any]:
    """The configured release terms as an effective policy, not an echo.

    The trigger is a customer setting; what it *means* for the withheld
    balance is the contract's answer, so it is computed here and carried on
    the record next to the raw setting.
    """
    trigger = str(trigger or "on_issue")
    if trigger == "half_release":
        return {
            "retention_release_policy": "half the withheld balance releases at the trigger; the remainder at final completion",
            "retention_release_share": number(half_fraction),
        }
    if trigger == "final_release":
        return {
            "retention_release_policy": "the withheld balance releases in full at final completion",
            "retention_release_share": 1.0,
        }
    return {
        "retention_release_policy": "the withheld balance releases in full on issue",
        "retention_release_share": 1.0,
    }


def _fingerprint(values: Dict[str, Any]) -> str:
    """A stable digest of the stored commercial terms.

    Versioning aid: two writes with the same figures share a fingerprint and
    any changed figure produces a new one, so an operator (and the audit
    trail) can tell settings versions apart without trusting a timestamp.
    """
    canonical = {
        key: values.get(key)
        for key in ("contract_reference",) + SETTING_KEYS
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]


def _derived(values: Dict[str, Any]) -> Dict[str, Any]:
    trigger = text(values.get("retention_release_trigger") or "on_issue")
    policy = _release_policy(
        trigger, number(values.get("retention_half_release_fraction"))
    )
    vat_enabled = boolean(values.get("vat_enabled"))
    vat_rate = number(values.get("vat_rate"))
    return {
        **policy,
        "vat_applicable": bool(vat_enabled and vat_rate > 0),
        "settings_fingerprint": _fingerprint(values),
    }


def _project(values: Dict[str, Any]) -> Dict[str, Any]:
    """Project a stored settings mapping onto the declared setting keys."""
    return {
        "contract_reference": text(values.get("contract_reference")),
        "retention_percentage": number(values.get("retention_percentage")),
        "retention_cap": number(values.get("retention_cap")),
        "retention_release_trigger": text(
            values.get("retention_release_trigger") or "on_issue"
        ),
        "retention_half_release_fraction": number(
            values.get("retention_half_release_fraction")
        ),
        "delay_damages_rate": number(values.get("delay_damages_rate")),
        "delay_damages_cap": number(values.get("delay_damages_cap")),
        "delay_damages_grace_days": int(number(values.get("delay_damages_grace_days"))),
        "vat_enabled": boolean(values.get("vat_enabled")),
        "vat_rate": number(values.get("vat_rate")),
        "actor_role": text(values.get("actor_role")),
    }


def _stored_for(tenant: str, contract: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """The stored settings for this contract, newest source first.

    The route supplies the tenant-scoped stored row. The in-process fallback
    is keyed by (tenant, contract) so one tenant's write can never answer
    another tenant's read.
    """
    supplied = payload.get("settings")
    if isinstance(supplied, dict) and supplied:
        return _project(supplied)
    if contract and (tenant, contract) in _WRITTEN:
        return _project(_WRITTEN[(tenant, contract)])
    return {}


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("settings_action") or "set")
    if action not in ("set", "get"):
        return refuse("unknown settings action: %s" % action)

    contract = text(payload.get("contract_reference"))
    tenant = text(payload.get("tenant_id") or "local")

    if action == "get":
        stored = _stored_for(tenant, contract, payload)
        configured = bool(stored)
        record = {
            "id": payload.get("id"),
            "contract_reference": contract or stored.get("contract_reference", ""),
            "retention_percentage": stored.get("retention_percentage", 0.0),
            "retention_cap": stored.get("retention_cap", 0.0),
            "retention_release_trigger": stored.get(
                "retention_release_trigger", "on_issue"
            ),
            "retention_half_release_fraction": stored.get(
                "retention_half_release_fraction", 0.0
            ),
            "delay_damages_rate": stored.get("delay_damages_rate", 0.0),
            "delay_damages_cap": stored.get("delay_damages_cap", 0.0),
            "delay_damages_grace_days": stored.get("delay_damages_grace_days", 0),
            "vat_enabled": stored.get("vat_enabled", False),
            "vat_rate": stored.get("vat_rate", 0.0),
            "actor_role": text(payload.get("actor_role") or stored.get("actor_role")),
            "settings_action": action,
            "configured": configured,
            "settings_source": "stored" if configured else "unconfigured",
            "authority_label": "layer 2: contract settings" if configured
            else "layer 2: contract settings (none recorded for this contract)",
        }
        record.update(_derived(stored))
        return ok(record)

    declared_rates = {}
    for key in RATE_SETTING_KEYS:
        raw = payload.get(key)
        if raw in (None, ""):
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return refuse("%s must be a numeric rate" % key)
        if value < 0:
            return refuse("%s must be a non-negative rate" % key)
        declared_rates[key] = value

    settings_value = {key: payload.get(key) for key in SETTING_KEYS}
    block_input = {
        "block": "construction",
        "key": "commercial_settings",
        "value": settings_value,
    }
    result = execute(
        "config",
        block_input,
        action=BLOCK_DEFAULT_ACTIONS.get("config") or "set",
    )
    failure = block_failed(result)
    if failure:
        return refuse("config block refused: %s" % failure)

    # The settings capability is where a customer-owned rate becomes a named
    # rate; the value and its name are written together so reads resolve it
    # through the one money accessor rather than re-deriving a number.
    for key, value in declared_rates.items():
        rates.declare(key, value)

    stored = _project(payload)
    if contract:
        _WRITTEN[(tenant, contract)] = dict(stored)

    record = {
        "id": payload.get("id"),
        "contract_reference": contract,
        "retention_percentage": stored["retention_percentage"],
        "retention_cap": stored["retention_cap"],
        "retention_release_trigger": stored["retention_release_trigger"],
        "retention_half_release_fraction": stored[
            "retention_half_release_fraction"
        ],
        "delay_damages_rate": stored["delay_damages_rate"],
        "delay_damages_cap": stored["delay_damages_cap"],
        "delay_damages_grace_days": stored["delay_damages_grace_days"],
        "vat_enabled": stored["vat_enabled"],
        "vat_rate": stored["vat_rate"],
        "actor_role": text(payload.get("actor_role")),
        "settings_action": action,
        "configured": True,
        "settings_source": "write",
        "authority_label": "layer 2: contract settings",
    }
    record.update(_derived(stored))
    return ok(record)
