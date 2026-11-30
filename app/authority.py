"""Authority ladder: 1 certified > 2 documents > 3 formulas > 4 procedures.

The ladder is versioned data: the winning layer is decided here, never by
the model. Every answer carries the layer it came from and any divergence.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

LAYERS: Dict[int, str] = {
    1: "certified",
    2: "documents",
    3: "formulas",
    4: "procedures",
}


def label(layer: int) -> str:
    return LAYERS.get(int(layer), "procedures")


def winner(claims: Iterable[Dict[str, Any]]) -> Dict[str, Any] | None:
    ranked = sorted(
        (claim for claim in claims if claim.get("layer") in LAYERS),
        key=lambda claim: (int(claim["layer"]), str(claim.get("source") or "")),
    )
    return ranked[0] if ranked else None


def divergences(claims: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    claims = list(claims)
    top = winner(claims)
    if top is None:
        return []
    return [
        {
            "source": claim.get("source"),
            "layer": label(int(claim.get("layer"))),
            "value": claim.get("value"),
        }
        for claim in claims
        if claim is not top and claim.get("value") != top.get("value")
    ]


def label_claim(layer: int, source: str, value: Any) -> Dict[str, Any]:
    return {"layer": int(layer), "authority": label(layer), "source": source, "value": value}


UNAVAILABLE = "unavailable"
_CERTIFIED_PENDING = {"", "pending", "rejected", "reject", "false", "no"}


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _certified(declared: bool, value: Any) -> bool:
    if not declared:
        return False
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() not in _CERTIFIED_PENDING


def label_answer(
    capability_id: str,
    spec: Any,
    result: Dict[str, Any] | None,
    payload: Dict[str, Any] | None = None,
    computed: Dict[str, Dict[str, Any]] | None = None,
    unavailable_reason: str | None = None,
) -> Dict[str, Any]:
    """Label every declared answer field with the layer that produced it.

    The label comes from the spec's own declarations (certified fields, the
    declared derived formulas, declared defaults) and from the result's
    metadata -- never from matching a field name against a table.
    """
    values: Dict[str, Any] = dict(payload or {})
    values.update(result or {})
    constraints = getattr(spec, "CONSTRAINTS", {}) or {}
    defaults = getattr(spec, "DEFAULTS", {}) or {}
    computed = computed or {}

    fields: Dict[str, str] = {}
    details: Dict[str, Dict[str, Any]] = {}
    unavailable: List[str] = []
    layers: List[int] = []

    for name in list(getattr(spec, "FIELDS", []) or []):
        rules = constraints.get(name) or {}
        value = values.get(name)
        if name in computed:
            entry = computed[name]
            if entry.get("computed"):
                layer = 3
                fields[name] = label(layer)
                details[name] = {
                    "layer": layer,
                    "authority": label(layer),
                    "origin": "computed by formula",
                    "formula": entry.get("formula"),
                    "source": entry.get("source"),
                }
                layers.append(layer)
                continue
            fields[name] = UNAVAILABLE
            details[name] = {
                "layer": None,
                "authority": UNAVAILABLE,
                "origin": "declared formula could not be evaluated",
                "formula": entry.get("formula"),
                "reason": entry.get("reason"),
            }
            unavailable.append(name)
            continue
        if _missing(value):
            declared = defaults.get(name)
            if name in defaults and not _missing(declared):
                layer = 4
                fields[name] = label(layer)
                details[name] = {
                    "layer": layer,
                    "authority": label(layer),
                    "origin": "declared default",
                }
                layers.append(layer)
                continue
            fields[name] = UNAVAILABLE
            details[name] = {
                "layer": None,
                "authority": UNAVAILABLE,
                "origin": unavailable_reason or "not supplied",
            }
            unavailable.append(name)
            continue
        if _certified(bool(rules.get("certified")), value):
            layer = 1
            fields[name] = label(layer)
            details[name] = {
                "layer": layer,
                "authority": label(layer),
                "origin": "owner decision",
            }
            layers.append(layer)
            continue
        layer = 4
        fields[name] = label(layer)
        details[name] = {
            "layer": layer,
            "authority": label(layer),
            "origin": "supplied by the caller/record",
        }
        layers.append(layer)

    overall_layer = min(layers) if layers else None
    return {
        "capability_id": capability_id,
        "overall": label(overall_layer) if overall_layer is not None else UNAVAILABLE,
        "overall_layer": overall_layer,
        "fields": fields,
        "field_details": details,
        "unavailable_fields": unavailable,
    }
