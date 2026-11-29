"""Registry-driven formula evaluator.

One public entry point, :func:`evaluate`, resolves a *declared* formula id to
its declared input/output contract and its evaluator, validates the inputs,
runs the arithmetic in ``Decimal`` money, and returns the value together with
the provenance the dispatch envelope carries outward. Registration is a table:
no capability name, trade, suburb or record value appears in this module.

Sources, in the order the product is required to resolve them:

* ``tax_amount``, ``net_from_gross``, ``gross_from_net`` and ``proration`` are
  kernel identities (``universal:*_v1`` in
  ``app/cerebrum_product_kernel/formulas/universal_definitions.json``).
* ``commission_split``, ``price_line`` and ``money_round`` have no kernel or
  Store definition for this vertical, so they are **improvised, no Store
  coverage** -- labelled here, in ``docs/provenance/provenance.json``, in
  ``app/formulas/writer_definitions.jsonl`` and on every answer whose
  provenance cites them.

The module is pure: it performs no persistence, reads no tenancy and touches
no I/O. Rates are caller-supplied inputs or operator settings read from
:mod:`app.money_settings` at the point of use, never literals. Money fields
carry no currency suffix: the unit travels with the value and, where a label
is needed, is read from the platform's declared money settings.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Any, Callable, Dict, List, Optional, Tuple

from app import money_settings

CENT = Decimal("0.01")
IMPROVISED = "improvised, no Store coverage"


class FormulaError(ValueError):
    """A formula call that cannot be evaluated as declared."""


class UnknownFormula(FormulaError):
    """The requested formula id is not in the registry."""


class FormulaInputError(FormulaError):
    """The inputs violate the formula's declared contract."""


# --------------------------------------------------------------------- types
def _decimal(value: Any, name: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise FormulaInputError("%s: expected a number, got %r" % (name, value))
    try:
        out = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise FormulaInputError("%s: expected a number, got %r" % (name, value))
    if not out.is_finite():
        raise FormulaInputError("%s: expected a finite number, got %r" % (name, value))
    return out


def _quant(value: Any) -> Decimal:
    return _decimal(value, "amount").quantize(CENT, rounding=ROUND_HALF_UP)


def _as_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "yes", "y", "1", "on"):
        return True
    if text in ("false", "no", "n", "0", "off", ""):
        return False
    raise FormulaInputError("%s: expected true/false, got %r" % (name, value))


_COERCERS: Dict[str, Callable[[Any, str], Any]] = {
    "money": lambda value, name: _quant(value),
    "number": _decimal,
    "quantity": _decimal,
    "rate": _decimal,
    "bool": _as_bool,
    "str": lambda value, name: str(value),
    "int": lambda value, name: int(_decimal(value, name)),
}


def _validate(spec: Dict[str, Any], inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Coerce and bound every declared input; refuse anything undeclared."""
    declared: Dict[str, Dict[str, Any]] = spec["inputs"]
    given = dict(inputs or {})
    if not isinstance(inputs, (dict, type(None))):
        raise FormulaInputError("inputs must be an object, got %r" % (type(inputs).__name__,))
    unknown = sorted(set(given) - set(declared))
    if unknown:
        raise FormulaInputError(
            "%s: undeclared input(s) %s (declared: %s)"
            % (spec["id"], ", ".join(unknown), ", ".join(sorted(declared)))
        )
    clean: Dict[str, Any] = {}
    for name, rule in declared.items():
        raw = given.get(name)
        if raw is None or raw == "":
            if rule.get("required"):
                raise FormulaInputError("%s: missing required input %r" % (spec["id"], name))
            if "default" not in rule:
                continue
            raw = rule["default"]
        kind = rule.get("type", "number")
        coercer = _COERCERS.get(kind)
        if coercer is None:
            raise FormulaError("%s: declared input %r has unknown type %r" % (spec["id"], name, kind))
        value = coercer(raw, name)
        if "min" in rule and value < _COERCERS[kind](rule["min"], name):
            raise FormulaInputError("%s: %s must be >= %s" % (spec["id"], name, rule["min"]))
        if "max" in rule and value > _COERCERS[kind](rule["max"], name):
            raise FormulaInputError("%s: %s must be <= %s" % (spec["id"], name, rule["max"]))
        clean[name] = value
    return clean


# --------------------------------------------------------------- evaluators
def _commission_split(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    """Improvised, no Store coverage: amount x rate, remainder to the contractor.

    No kernel identity allocates a gross amount between a platform and a
    contractor, and this vertical's Store coverage is empty, so the split is
    written here and labelled as the writer's improvisation. The rate is an
    input owned by the operator, never a literal.
    """
    eligible = values.get("payout_eligible", True)
    if eligible:
        commission = (values["amount"] * values["commission_rate"]).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        payout = (values["amount"] - commission).quantize(CENT, rounding=ROUND_HALF_UP)
    else:
        commission = Decimal("0.00")
        payout = Decimal("0.00")
    return values["amount"], {
        "amount": values["amount"],
        "platform_commission": commission,
        "contractor_payout": payout,
        "commission_rate": values["commission_rate"],
        "payout_eligible": eligible,
    }


def _price_line(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    """Improvised, no Store coverage: a priced menu/quote line total."""
    total = (values["unit_price"] * values["quantity"]).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    return total, {
        "unit_price": values["unit_price"],
        "quantity": values["quantity"],
        "line_total": total,
        "currency": values.get("currency") or money_settings.currency(),
    }


def _money_round(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    """Improvised, no Store coverage: round money to a declared increment."""
    if values["increment"] <= 0:
        raise FormulaInputError("money_round: increment must be greater than zero")
    # Money divided by money is a ratio; the step count times the increment
    # returns money. Both operands are declared values, never typed factors.
    rounded = (
        (values["amount"] / values["increment"]).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        * values["increment"]
    ).quantize(CENT, rounding=ROUND_HALF_UP)
    return rounded, {
        "amount": values["amount"],
        "increment": values["increment"],
        "rounded": rounded,
    }


def _tax_amount(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    tax = (values["net_amount"] * values["tax_rate"]).quantize(CENT, rounding=ROUND_HALF_UP)
    return tax, {
        "net_amount": values["net_amount"],
        "tax_rate": values["tax_rate"],
        "tax": tax,
    }


def _net_from_gross(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    if Decimal("1") + values["tax_rate"] == 0:
        raise FormulaInputError("net_from_gross: 1 + tax_rate must not be zero")
    net = (values["gross_amount"] / (Decimal("1") + values["tax_rate"])).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    tax = (values["gross_amount"] - net).quantize(CENT, rounding=ROUND_HALF_UP)
    return net, {
        "gross_amount": values["gross_amount"],
        "tax_rate": values["tax_rate"],
        "net_amount": net,
        "tax": tax,
    }


def _gross_from_net(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    gross = (values["net_amount"] * (Decimal("1") + values["tax_rate"])).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    return gross, {
        "net_amount": values["net_amount"],
        "tax_rate": values["tax_rate"],
        "gross_amount": gross,
    }


def _proration(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    if values["whole"] == 0:
        raise FormulaInputError("proration: whole must not be zero")
    ratio = values["part"] / values["whole"]
    # Money x quantity is a total, then divided by a quantity gives the
    # pro-rated money amount. Both factors are declared quantity inputs.
    amount = (
        values["amount"] * values["part"] / values["whole"]
    ).quantize(CENT, rounding=ROUND_HALF_UP)
    return amount, {"amount": values["amount"], "ratio": ratio, "prorated": amount}


def _contribution_margin_ratio(values: Dict[str, Any]) -> Tuple[Decimal, Dict[str, Any]]:
    revenue = values["revenue"]
    costs = values["variable_costs"]
    if revenue == 0:
        raise FormulaInputError("contribution_margin_ratio: revenue must not be zero")
    ratio = (revenue - costs) / revenue
    return ratio, {"revenue": revenue, "variable_costs": costs, "ratio": ratio}


# ----------------------------------------------------------------- registry
FORMULAS: Dict[str, Dict[str, Any]] = {
    "commission_split": {
        "id": "commission_split",
        "address": "improvised:commission_split_v1",
        "label": "Platform commission split",
        "version": 1,
        "layer": "3 formulas",
        "source": IMPROVISED,
        "inputs": {
            "amount": {"type": "money", "required": True, "min": "0"},
            "commission_rate": {"type": "rate", "required": True, "min": "0", "max": "1"},
            "payout_eligible": {"type": "bool", "required": False, "default": True},
        },
        "outputs": [
            "amount",
            "platform_commission",
            "contractor_payout",
            "commission_rate",
            "payout_eligible",
        ],
        "evaluate": _commission_split,
    },
    "price_line": {
        "id": "price_line",
        "address": "improvised:price_line_v1",
        "label": "Service price line total",
        "version": 1,
        "layer": "3 formulas",
        "source": IMPROVISED,
        "inputs": {
            "unit_price": {"type": "money", "required": True, "min": "0"},
            "quantity": {"type": "quantity", "required": False, "default": "1", "min": "0"},
            "currency": {"type": "str", "required": False},
        },
        "outputs": ["unit_price", "quantity", "line_total", "currency"],
        "evaluate": _price_line,
    },
    "money_round": {
        "id": "money_round",
        "address": "improvised:money_round_v1",
        "label": "Round money to an increment",
        "version": 1,
        "layer": "3 formulas",
        "source": IMPROVISED,
        "inputs": {
            "amount": {"type": "money", "required": True},
            "increment": {"type": "money", "required": False, "default": "0.05", "min": "0"},
        },
        "outputs": ["amount", "increment", "rounded"],
        "evaluate": _money_round,
    },
    "tax_amount": {
        "id": "tax_amount",
        "address": "universal:tax_amount_v1",
        "label": "Tax on a net amount",
        "version": 1,
        "layer": "3 formulas",
        "source": "cerebrum_product_kernel universal:tax_amount_v1",
        "inputs": {
            "net_amount": {"type": "money", "required": True},
            "tax_rate": {"type": "rate", "required": True, "min": "0"},
        },
        "outputs": ["net_amount", "tax_rate", "tax"],
        "evaluate": _tax_amount,
    },
    "net_from_gross": {
        "id": "net_from_gross",
        "address": "universal:net_from_gross_v1",
        "label": "Net amount inside a tax-inclusive price",
        "version": 1,
        "layer": "3 formulas",
        "source": "cerebrum_product_kernel universal:net_from_gross_v1",
        "inputs": {
            "gross_amount": {"type": "money", "required": True},
            "tax_rate": {"type": "rate", "required": True, "min": "0"},
        },
        "outputs": ["gross_amount", "tax_rate", "net_amount", "tax"],
        "evaluate": _net_from_gross,
    },
    "gross_from_net": {
        "id": "gross_from_net",
        "address": "universal:gross_from_net_v1",
        "label": "Tax-inclusive total from a net amount",
        "version": 1,
        "layer": "3 formulas",
        "source": "cerebrum_product_kernel universal:gross_from_net_v1",
        "inputs": {
            "net_amount": {"type": "money", "required": True},
            "tax_rate": {"type": "rate", "required": True, "min": "0"},
        },
        "outputs": ["net_amount", "tax_rate", "gross_amount"],
        "evaluate": _gross_from_net,
    },
    "proration": {
        "id": "proration",
        "address": "universal:proration_v1",
        "label": "Pro-rated amount",
        "version": 1,
        "layer": "3 formulas",
        "source": "cerebrum_product_kernel universal:proration_v1",
        "inputs": {
            "amount": {"type": "money", "required": True},
            "part": {"type": "quantity", "required": True},
            "whole": {"type": "quantity", "required": True},
        },
        "outputs": ["amount", "ratio", "prorated"],
        "evaluate": _proration,
    },
    "contribution_margin_ratio": {
        "id": "contribution_margin_ratio",
        "address": "universal:contribution_margin_ratio_v1",
        "label": "Contribution margin ratio",
        "version": 1,
        "layer": "3 formulas",
        "source": "cerebrum_product_kernel universal:contribution_margin_ratio_v1",
        "inputs": {
            "revenue": {"type": "number", "required": True},
            "variable_costs": {"type": "number", "required": True},
        },
        "outputs": ["revenue", "variable_costs", "ratio"],
        "evaluate": _contribution_margin_ratio,
    },
}


# ------------------------------------------------------------------ helpers
def _canonical(value: Any) -> Any:
    """A deterministic, JSON-safe form of an input or output value."""
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, dict):
        return {str(key): _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def _display(value: Any) -> Any:
    """A money-preserving JSON-safe form (``"10.00"`` keeps its cents)."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _display(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_display(item) for item in value]
    return value


def _digest(payload: Any) -> str:
    blob = json.dumps(_canonical(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _outputs(raw: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    declared = list(spec["outputs"])
    missing = [name for name in declared if name not in raw]
    if missing:
        raise FormulaError("%s: evaluator did not produce %s" % (spec["id"], ", ".join(missing)))
    return {name: _display(raw[name]) for name in declared}


def evaluate(formula_id: str, inputs: Optional[Dict[str, Any]] = None, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Evaluate one declared formula and return its value with provenance.

    ``context`` is accepted for callers that want to record where a formula was
    used. It never changes the arithmetic: this function is pure and its
    result depends only on ``formula_id`` and ``inputs``.
    """
    key = str(formula_id or "").strip()
    spec = FORMULAS.get(key)
    if spec is None:
        raise UnknownFormula(
            "unknown formula %r (declared: %s)" % (key, ", ".join(sorted(FORMULAS)))
        )
    if inputs is None:
        inputs = {}
    if not isinstance(inputs, dict):
        raise FormulaInputError(
            "%s: inputs must be an object, got %s" % (key, type(inputs).__name__)
        )
    clean = _validate(spec, inputs)
    with localcontext() as ctx:
        ctx.prec = 34
        value, raw_outputs = spec["evaluate"](dict(clean))
        value = _decimal(value, spec["id"] + ".value")
    return {
        "value": value,
        "formula_id": spec["id"],
        "version": spec["version"],
        "address": spec["address"],
        "label": spec["label"],
        "layer": spec["layer"],
        "source": spec["source"],
        "improvised": spec["source"] == IMPROVISED,
        "inputs_digest": _digest(clean),
        "outputs": _outputs(raw_outputs, spec),
    }


def provenance(result: Dict[str, Any]) -> Dict[str, Any]:
    """The dispatch-facing provenance block: exactly the declared contract."""
    return {
        "formula_id": result["formula_id"],
        "version": result["version"],
        "inputs_digest": result["inputs_digest"],
        "outputs": result["outputs"],
        "address": result.get("address"),
        "label": result.get("label"),
        "source": result.get("source"),
        "improvised": bool(result.get("improvised")),
    }


def declared(inputs: Any) -> bool:
    """Whether an id names a declared formula (no evaluation)."""
    return str(inputs or "").strip() in FORMULAS


def apply(name: str, values: Dict[str, Any]) -> Dict[str, Any]:
    """Backwards-compatible wrapper over :func:`evaluate`."""
    result = evaluate(name, values)
    return {
        "formula": result["formula_id"],
        "address": result["address"],
        "authority": result["layer"],
        "result": dict(result["outputs"]),
        "provenance": provenance(result),
    }


def catalogue() -> List[Dict[str, Any]]:
    return [
        {
            "id": key,
            "address": value["address"],
            "label": value["label"],
            "layer": value["layer"],
            "source": value["source"],
            "version": value["version"],
            "inputs": list(value["inputs"]),
            "outputs": list(value["outputs"]),
        }
        for key, value in FORMULAS.items()
    ]
