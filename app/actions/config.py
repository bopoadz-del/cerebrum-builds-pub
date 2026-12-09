"""Config: the operator's runtime settings, read -- never typed into code.

A setting is declared here (persisted as this capability's record) or served
from the deploy environment through app.money_settings. The answer states the
effective value, where it came from, and the exact environment name the
operator must set when it is missing. Secret values are reported as "set" /
"unset", never echoed.

SCOPE
  READS  the request payload, the deploy environment, app.money_settings
  WRITES the response only (the route persists the audit-able record)
  NEVER  writing a secret value back, inventing a setting nobody declared
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from app import money_settings

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "config"
ENTITY = "config"
BLOCK_IDS = []

NAMESPACES = ["platform", "business", "pricing", "notification"]

SETTINGS: Dict[str, Dict[str, str]] = {
    "PLATFORM_COUNTRY": {"env": "PLATFORM_COUNTRY", "source": "money_settings", "secret": "no",
                         "why": "declared country for money documents"},
    "PLATFORM_CURRENCY": {"env": "PLATFORM_CURRENCY", "source": "money_settings", "secret": "no",
                          "why": "currency every money figure is labelled with"},
    "PLATFORM_TAX_RATE": {"env": "PLATFORM_TAX_RATE", "source": "money_settings", "secret": "no",
                          "why": "tax rate applied to quotes and invoices"},
    "PLATFORM_RATE_DEPOSIT": {"env": "PLATFORM_RATE_DEPOSIT", "source": "money_settings", "secret": "no",
                              "why": "up-front deposit rate on a quote or invoice"},
    "PLATFORM_TOKEN": {"env": "PLATFORM_TOKEN", "source": "environment", "secret": "yes",
                       "why": "bearer token for the platform tenant"},
    "TENANT_TOKENS": {"env": "TENANT_TOKENS", "source": "environment", "secret": "yes",
                      "why": "token:tenant pairs for further tenants"},
    "SMTP_HOST": {"env": "SMTP_HOST", "source": "environment", "secret": "no",
                  "why": "outbound mail host"},
    "CONTRACTOR_TOKENS": {"env": "CONTRACTOR_TOKENS", "source": "environment",
                          "secret": "yes",
                          "why": "token:contractor_id pairs for the field view"},
}


def _environment_value(name: str) -> Optional[str]:
    if name == "PLATFORM_COUNTRY":
        try:
            return money_settings.country()
        except money_settings.MoneySettingMissing:
            return None
    if name == "PLATFORM_CURRENCY":
        try:
            return money_settings.currency()
        except money_settings.MoneySettingMissing:
            return None
    if name == "PLATFORM_TAX_RATE":
        try:
            return str(money_settings.tax_rate())
        except money_settings.MoneySettingMissing:
            return None
    if name == "PLATFORM_RATE_DEPOSIT":
        try:
            return str(money_settings.rate("deposit"))
        except money_settings.MoneySettingMissing:
            return None
    raw = (os.getenv(name) or "").strip()
    return raw or None


def _describe(setting_key: str) -> Dict[str, Any]:
    """Describe any setting key, declared or not, with a uniform shape.

    Every answer carries the same keys (status, source, value, env_name,
    secret, known) so a caller can render one or many settings without a
    special case, and a key nobody declared is reported as unknown rather
    than raising.
    """
    meta = SETTINGS.get(setting_key)
    if meta is None:
        return {"setting": setting_key, "known": False, "status": "unknown setting",
                "source": "unknown", "env_name": setting_key, "secret": "unknown",
                "value": None, "why": "no setting by this name is declared"}
    value = _environment_value(setting_key)
    shown = None if value is None or meta["secret"] == "yes" else value
    return {
        "setting": setting_key,
        "known": True,
        "env_name": meta["env"],
        "status": "configured" if value is not None else "missing",
        "source": "environment" if value is not None else "unset",
        "secret": meta["secret"],
        "value": shown,
        "why": meta["why"],
    }


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    namespace = str(data.get("namespace") or "platform")
    if namespace not in NAMESPACES:
        return {"ok": False, "error": "namespace must be one of: %s" % ", ".join(NAMESPACES)}

    key = str(data.get("key") or "").strip()
    declared = data.get("value")
    if not key:
        # No key named: report every setting this platform knows, with its
        # status, so the operator can see what still needs to be set.
        return {
            "ok": True,
            "record": {"key": "settings", "value": None, "namespace": namespace},
            "configured": all(_describe(name)["status"] == "configured" for name in SETTINGS),
            "setting_ref": "%s:settings" % namespace,
            "status": "reported",
            "settings": [_describe(name) for name in sorted(SETTINGS)],
        }

    description = _describe(key)
    has_declared = declared not in (None, "")
    effective = declared if has_declared else description.get("value")
    source = "declared record" if has_declared else description.get("source", "unknown")
    status = "configured" if effective not in (None, "") else (
        "missing" if description.get("known") else "unknown setting")
    record = {"key": key, "value": effective, "namespace": namespace}
    answer = {
        "ok": True,
        "record": record,
        "configured": status == "configured",
        "setting_ref": "%s:%s" % (namespace, key),
        "status": status,
        "source": source,
        "env_name": description.get("env_name"),
        "known": description.get("known"),
        "secret": description.get("secret"),
        # Where the runtime itself reads a known setting from, so an operator
        # can see when a declared record is documentation rather than the
        # value the money paths use.
        "runtime_source": description.get("source"),
    }
    return answer
