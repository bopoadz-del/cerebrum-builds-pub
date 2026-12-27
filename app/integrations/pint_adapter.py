"""Adapter over the pulled pint_validation block for the stated concrete and ambient ranges only."""

from __future__ import annotations

import math
from typing import Any

from factory_stamped.store_blocks import run

from app.config import policy
from app.core.errors import unprocessable


def _range_for(kind: str) -> tuple[float, float, str]:
    if kind == "concrete":
        return policy.CONCRETE_TEMP_MIN_C, policy.CONCRETE_TEMP_MAX_C, "concrete_temp_c"
    if kind == "ambient":
        return policy.AMBIENT_TEMP_MIN_C, policy.AMBIENT_TEMP_MAX_C, "ambient_temp_c"
    raise ValueError(f"unknown temperature kind: {kind}")


def validate_temperature(value: Any, kind: str, *, field: str | None = None) -> float:
    """Check syntactic, dimensional and the caller-supplied stated range; no empirical site rule of thumb."""
    low, high, default_field = _range_for(kind)
    field_name = field or default_field
    if isinstance(value, bool) or value is None:
        raise unprocessable(f"{field_name} must be a finite number between {low:g} and {high:g} degrees C", field=field_name)
    if isinstance(value, (int, float)) and not math.isfinite(float(value)):
        raise unprocessable(f"{field_name} must be a finite number between {low:g} and {high:g} degrees C", field=field_name)
    ctx = {
        "metric": "temperature_degc",
        "physical_min": low,
        "physical_max": high,
        "empirical_min": low,
        "empirical_max": high,
        "strict": True,
    }
    try:
        result = run(
            "pint_validation",
            input={"value": value, "unit": "degC", "context": ctx},
        )
    except Exception as exc:  # noqa: BLE001 - a refused figure is answered with the field's name
        raise unprocessable(
            f"{field_name} must be a finite number between {low:g} and {high:g} degrees C",
            field=field_name,
        ) from exc
    if not isinstance(result, dict) or result.get("overall") != "pass":
        reason = "does not pass the stated range check"
        if isinstance(result, dict):
            stages = result.get("stages") or {}
            first = result.get("first_failure")
            if first and isinstance(stages.get(first), dict):
                reason = stages[first].get("reason") or reason
        raise unprocessable(
            f"{field_name} must be a finite number between {low:g} and {high:g} degrees C: {reason}",
            field=field_name,
        )
    checked = result.get("value", value)
    try:
        number = float(checked)
    except (TypeError, ValueError) as exc:
        raise unprocessable(
            f"{field_name} must be a finite number between {low:g} and {high:g} degrees C",
            field=field_name,
        ) from exc
    if not math.isfinite(number):
        raise unprocessable(
            f"{field_name} must be a finite number between {low:g} and {high:g} degrees C",
            field=field_name,
        )
    return number
