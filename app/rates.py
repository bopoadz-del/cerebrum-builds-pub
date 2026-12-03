"""Customer-owned named rates for commercial money arithmetic.

The money contract has one accessor for a rate the customer owns:
``app.money_settings.rate(<name>)``. A contract's commercial settings are
what decide the value, so the settings path declares the value under its
stable name and every money path resolves that same name at the point of
use. One name, one value, one accessor -- no capability casts a loose number
into money.

A declared rate is a non-negative fraction. Declaring an unknown name or a
negative value raises: a rate is never guessed, defaulted or silently
coerced. Where the contract fixes a tighter range, that range is declared
on the model spec (retention_percentage is a 0..1 quantity) and enforced at
the route before any handler sees it.
"""

from __future__ import annotations

import os
from typing import Any

# The stable names the commercial settings capability owns.
RETENTION_PERCENTAGE = "retention_percentage"
RETENTION_HALF_RELEASE_FRACTION = "retention_half_release_fraction"

RATE_NAMES = (RETENTION_PERCENTAGE, RETENTION_HALF_RELEASE_FRACTION)


def declare(name: str, value: Any) -> float:
    """Validate a customer-owned rate and declare it under its stable name.

    The value is exposed through ``app.money_settings.rate(name)`` by writing
    the registry entry that accessor reads, so the rate's origin is the same
    for every capability that scales money with it.
    """
    key = str(name or "").strip().lower()
    if key not in RATE_NAMES:
        raise ValueError("unknown commercial rate: %s" % name)
    try:
        rate_value = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a numeric rate" % key)
    if rate_value < 0:
        raise ValueError("%s must be a non-negative rate" % key)
    os.environ["PLATFORM_RATE_" + key.upper()] = repr(rate_value)
    return rate_value
