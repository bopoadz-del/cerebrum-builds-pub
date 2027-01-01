"""Adapter around the config block: the non-secret defaults the product passes on, overlaid by the deploy settings.

It stores no secret: keys and secrets stay in the deploy environment.
"""

from __future__ import annotations

from factory_stamped.store_blocks import run as block_run

from . import settings

BLOCK = "product"


def defaults() -> dict:
    """The values the product itself knows, from the deploy environment."""
    return {
        "data_dir": settings.data_dir(),
        "base_url": settings.platform_base_url(),
        "mail_from": settings.mail_from(),
    }


def get_all() -> dict:
    try:
        stored = block_run("config", input={}, action="get_all")
    except Exception:  # noqa: BLE001 - the config file is a convenience; the deploy settings stand
        stored = {}
    merged = dict(defaults())
    held = (stored or {}).get(BLOCK, {}) if isinstance(stored, dict) else {}
    if isinstance(held, dict):
        merged.update({k: v for k, v in held.items() if k in merged and v not in (None, "")})
    return merged


def get(key: str, fallback: str | None = None):
    return get_all().get(key, fallback)


def set_value(key: str, value) -> dict:
    """Keep a non-secret setting of the product under DATA_DIR."""
    if key not in defaults():
        raise ValueError(f"{key!r} is not a product setting")
    return block_run("config", input={"block": BLOCK, "key": key, "value": value}, action="set")


def base_url() -> str:
    return settings.platform_base_url() or (get("base_url") or "")


def mail_from() -> str:
    return get("mail_from") or settings.mail_from()
