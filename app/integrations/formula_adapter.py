"""Adapter over the pulled formula_executor block: only general arithmetic, unit and date formulas at this level."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run

GENERAL_FORMULA_KEYS = ("arithmetic_step", "calendar_date_step", "pe_unit_convert")


def list_supported() -> dict[str, Any]:
    """The general formulas this level uses, discovered from the block rather than hardwired."""
    result = run("formula_executor", operation="list")
    library = result.get("formula_library") if isinstance(result, dict) else None
    if not isinstance(library, dict):
        return {}
    return {key: library[key] for key in GENERAL_FORMULA_KEYS if key in library}


def is_supported(key: str) -> bool:
    return key in GENERAL_FORMULA_KEYS and key in list_supported()


def run_general(formula_key: str, input_values: dict[str, Any]) -> dict[str, Any]:
    if formula_key not in GENERAL_FORMULA_KEYS:
        raise ValueError(
            "At this level only general arithmetic, unit-conversion and date formulas are answered"
        )
    if formula_key not in list_supported():
        raise ValueError(f"The formula {formula_key!r} is not held by the formula block")
    try:
        result = run("formula_executor", formula_key=formula_key, input_values=input_values)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(str(exc)) from exc
    if not isinstance(result, dict):
        raise ValueError("The formula block gave no answer")
    if result.get("status") == "error":
        raise ValueError(result.get("error") or "The formula could not be worked")
    return result
