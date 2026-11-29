"""The formula registry: one declared entry point, typed refusals, provenance."""

from decimal import Decimal

import pytest

from app import formulas
from app.formulas import FormulaInputError, UnknownFormula


def test_evaluate_returns_value_and_provenance_not_a_bare_number():
    out = formulas.evaluate(
        "commission_split", {"amount": "100.00", "commission_rate": "0.30"}
    )
    assert isinstance(out["value"], Decimal)
    assert out["formula_id"] == "commission_split"
    assert out["version"] == 1
    assert len(out["inputs_digest"]) == 64
    assert out["outputs"]["platform_commission"] == "30.00"
    assert out["outputs"]["contractor_payout"] == "70.00"


def test_inputs_digest_is_deterministic_and_input_sensitive():
    one = formulas.evaluate("tax_amount", {"net_amount": "50.00", "tax_rate": "0.1"})
    two = formulas.evaluate("tax_amount", {"net_amount": 50, "tax_rate": 0.10})
    three = formulas.evaluate("tax_amount", {"net_amount": "51.00", "tax_rate": "0.1"})
    assert one["inputs_digest"] == two["inputs_digest"]
    assert one["inputs_digest"] != three["inputs_digest"]
    assert one["outputs"] == {"net_amount": "50.00", "tax_rate": "0.1", "tax": "5.00"}


def test_any_declared_formula_is_reachable_by_id_without_special_casing():
    for row in formulas.catalogue():
        assert formulas.declared(row["id"])
        assert row["inputs"] and row["outputs"] and row["address"]


def test_unknown_formula_raises_a_typed_error_not_a_default():
    with pytest.raises(UnknownFormula):
        formulas.evaluate("no_such_formula", {})


def test_missing_and_undeclared_inputs_are_refused():
    with pytest.raises(FormulaInputError):
        formulas.evaluate("commission_split", {"commission_rate": "0.3"})
    with pytest.raises(FormulaInputError):
        formulas.evaluate(
            "commission_split",
            {"amount": "1.00", "commission_rate": "0.3", "trade": "plumbing"},
        )
    with pytest.raises(FormulaInputError):
        formulas.evaluate("commission_split", {"amount": "x", "commission_rate": "0.3"})


def test_commission_split_allocates_the_whole_amount_at_the_supplied_rate():
    out = formulas.evaluate(
        "commission_split", {"amount": "240.00", "commission_rate": "0.30"}
    )
    commission = Decimal(out["outputs"]["platform_commission"])
    payout = Decimal(out["outputs"]["contractor_payout"])
    assert commission == Decimal("72.00")
    assert commission + payout == Decimal("240.00")


def test_refundable_entries_are_not_paid_out():
    out = formulas.evaluate(
        "commission_split",
        {"amount": "80.00", "commission_rate": "0.30", "payout_eligible": False},
    )
    assert out["outputs"]["platform_commission"] == "0.00"
    assert out["outputs"]["contractor_payout"] == "0.00"


def test_kernel_tax_definitions_are_used_by_address():
    exclusive = formulas.evaluate("tax_amount", {"net_amount": "100.00", "tax_rate": "0.10"})
    inclusive = formulas.evaluate("net_from_gross", {"gross_amount": "110.00", "tax_rate": "0.10"})
    assert exclusive["address"] == "universal:tax_amount_v1"
    assert exclusive["outputs"]["tax"] == "10.00"
    assert inclusive["address"] == "universal:net_from_gross_v1"
    assert inclusive["outputs"]["net_amount"] == "100.00"
    assert inclusive["outputs"]["tax"] == "10.00"


def test_price_line_and_rounding_are_declared_formulas():
    line = formulas.evaluate("price_line", {"unit_price": "120.00", "quantity": "2"})
    assert line["outputs"]["line_total"] == "240.00"
    rounded = formulas.evaluate("money_round", {"amount": "10.03"})
    assert rounded["outputs"]["rounded"] == "10.05"


def test_formula_layer_is_pure_and_improvised_rows_are_labelled():
    first = formulas.evaluate("price_line", {"unit_price": "9.99"})
    second = formulas.evaluate("price_line", {"unit_price": "9.99"})
    assert first["inputs_digest"] == second["inputs_digest"]
    improvised = [row for row in formulas.catalogue() if row["source"].startswith("improvised")]
    assert {row["id"] for row in improvised} == {"commission_split", "price_line", "money_round"}
    for row in improvised:
        assert row["source"] == formulas.IMPROVISED
