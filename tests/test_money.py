"""Exact Decimal AED validation, configured fee/VAT calculation, fils rounding,
correction deltas and refusal of bad money."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app import money
from tests.conftest import auth_headers, job_payload, signup


def test_parse_money_accepts_valid_and_exact_2dp():
    assert money.parse_money(500, "budget_aed") == Decimal("500.00")
    assert money.parse_money("450.10", "amount_aed") == Decimal("450.10")
    assert money.parse_money("450.100", "amount_aed") == Decimal("450.10")


@pytest.mark.parametrize("value", [0, 0.0, -1, -0.01, "abc", "", None, True, 10.005, 10000001])
def test_parse_money_refuses_bad_values(value):
    with pytest.raises(money.MoneyError) as info:
        money.parse_money(value, "amount_aed")
    assert info.value.field == "amount_aed"


def test_currency_must_match_deploy_currency():
    assert money.validate_currency("AED") == "AED"
    with pytest.raises(money.MoneyError) as info:
        money.validate_currency("USD")
    assert info.value.field == "currency"
    with pytest.raises(money.MoneyError):
        money.validate_currency("aed")


def test_quote_uses_configured_rates_and_whole_price_vat():
    # Conftest sets PLATFORM_TAX_RATE=0.05 and PLATFORM_RATE_PLATFORM_FEE=0.05.
    quote = money.quote(Decimal("500.00"), tax_inclusive=False)
    assert quote["fee_aed"] == Decimal("25.00")
    assert quote["vat_aed"] == Decimal("25.00")  # 5% of the whole price, not of the fee
    assert quote["contractor_net_aed"] == Decimal("475.00")
    assert quote["hold_total_aed"] == Decimal("525.00")
    assert quote["rounding_rule"].startswith("ROUND_HALF_UP")


def test_quote_tax_inclusive_price():
    quote = money.quote(Decimal("525.00"), tax_inclusive=True)
    assert quote["fee_aed"] == Decimal("26.25")
    assert quote["vat_aed"] == Decimal("25.00")  # portion of the whole inclusive price
    assert quote["contractor_net_aed"] == Decimal("473.75")
    assert quote["hold_total_aed"] == Decimal("525.00")


def test_fils_rounding_is_half_up():
    # 100.10 * 0.05 = 5.005 -> 5.01 under ROUND_HALF_UP
    quote = money.quote(Decimal("100.10"), tax_inclusive=False)
    assert quote["fee_aed"] == Decimal("5.01")
    assert quote["vat_aed"] == Decimal("5.01")
    assert quote["contractor_net_aed"] == Decimal("95.09")


def test_correction_deltas():
    deltas = money.adjustment_deltas(Decimal("150.00"), tax_inclusive=False)
    assert deltas["adjustment_fee"] == Decimal("7.50")
    assert deltas["adjustment_vat"] == Decimal("7.50")
    assert deltas["adjustment_net"] == Decimal("142.50")

    negative = money.adjustment_deltas(Decimal("-100.00"), tax_inclusive=False)
    assert negative["adjustment_fee"] == Decimal("-5.00")
    assert negative["adjustment_vat"] == Decimal("-5.00")
    assert negative["adjustment_net"] == Decimal("-95.00")

    inclusive = money.adjustment_deltas(Decimal("105.00"), tax_inclusive=True)
    assert inclusive["adjustment_vat"] == Decimal("5.00")
    assert inclusive["adjustment_fee"] == Decimal("5.25")
    assert inclusive["adjustment_net"] == Decimal("94.75")


def test_missing_rate_names_the_setting(monkeypatch):
    monkeypatch.delenv("PLATFORM_TAX_RATE")
    with pytest.raises(Exception) as info:
        money.quote(Decimal("100.00"))
    assert "PLATFORM_TAX_RATE" in str(info.value)

    monkeypatch.setenv("PLATFORM_TAX_RATE", "0.05")
    monkeypatch.delenv("PLATFORM_RATE_PLATFORM_FEE")
    with pytest.raises(Exception) as info2:
        money.quote(Decimal("100.00"))
    assert "PLATFORM_RATE_PLATFORM_FEE" in str(info2.value)


def test_bad_money_is_refused_on_job_route_and_nothing_is_stored(client):
    signup(client, "customer@handy.ae", ["customer"], "Customer One")
    headers = auth_headers(client, "customer@handy.ae")

    for bad in ({"budget_aed": 0}, {"budget_aed": -5}, {"budget_aed": "abc"},
                {"budget_aed": 10.005}, {"currency": "USD"}, {"currency": "aed"}):
        response = client.post("/v1/jobs", json=job_payload(**bad), headers=headers)
        assert response.status_code == 422, (bad, response.text)
        field = "budget_aed" if "budget_aed" in bad else "currency"
        assert field in response.text

    # No partial record from any refused creation.
    jobs = client.get("/v1/jobs", headers=headers)
    assert jobs.status_code == 200 and jobs.json() == []

    # Missing required field names the field and stores nothing.
    payload = job_payload()
    del payload["description"]
    missing = client.post("/v1/jobs", json=payload, headers=headers)
    assert missing.status_code == 422
    assert "description" in missing.text

    # Invalid fixed-set value refused.
    bad_trade = client.post("/v1/jobs", json=job_payload(trade_category="gardening"), headers=headers)
    assert bad_trade.status_code == 422
    assert "trade_category" in bad_trade.text

    # Past preferred date is refused relative to HANDY_TIMEZONE.
    from datetime import timedelta
    from app import config
    yesterday = (config.local_today() - timedelta(days=1)).isoformat()
    past = client.post("/v1/jobs", json=job_payload(preferred_date=yesterday), headers=headers)
    assert past.status_code == 422
    assert "preferred_date" in past.text


def test_missing_rate_on_award_answers_naming_setting_and_stores_nothing(client, monkeypatch):
    signup(client, "admin@handy.ae", ["admin"], "Admin One")
    signup(client, "customer@handy.ae", ["customer"], "Customer One")
    signup(client, "contractor@handy.ae", ["contractor"], "Contractor One")
    admin = auth_headers(client, "admin@handy.ae")
    customer = auth_headers(client, "customer@handy.ae")
    contractor = auth_headers(client, "contractor@handy.ae")

    cert = client.post(
        "/v1/certificates",
        headers=contractor,
        files={"document": ("license.pdf", b"Trade licence", "application/pdf")},
        data={"trade_category": "plumbing", "certificate_type": "trade_license",
              "certificate_number": "DED-1", "expires_on": "2035-12-31"},
    )
    assert cert.status_code == 200, cert.text
    review = client.post(f"/v1/certificates/{cert.json()['certificate_id']}/review",
                         json={"decision": "approved", "reason": "ok"}, headers=admin)
    assert review.status_code == 200, review.text

    job = client.post("/v1/jobs", json=job_payload(), headers=customer)
    assert job.status_code == 200, job.text
    job_id = job.json()["job_id"]
    bid = client.post(f"/v1/jobs/{job_id}/bids",
                      json={"amount_aed": 450.0, "currency": "AED", "duration_days": 2},
                      headers=contractor)
    assert bid.status_code == 200, bid.text

    monkeypatch.delenv("PLATFORM_TAX_RATE")
    failed = client.post(f"/v1/jobs/{job_id}/award", json={"bid_id": bid.json()["bid_id"]},
                         headers=customer)
    assert failed.status_code == 503
    assert "PLATFORM_TAX_RATE" in failed.text

    # Nothing changed: job still open, no hold or invoice exists.
    job_after = client.get(f"/v1/jobs/{job_id}", headers=customer)
    assert job_after.json()["status"] == "open"
    assert job_after.json()["agreed_price_aed"] is None
    ledger = client.get("/v1/ledger", headers=admin)
    assert ledger.status_code == 200
    assert all(entry["entry_type"] != "hold" for entry in ledger.json())


def test_edit_open_job_and_refuse_bad_currency(client):
    signup(client, "customer@handy.ae", ["customer"], "Customer One")
    headers = auth_headers(client, "customer@handy.ae")
    created = client.post("/v1/jobs", json=job_payload(budget_aed=500.0), headers=headers)
    assert created.status_code == 200, created.text
    job_id = created.json()["job_id"]

    edited = client.patch(f"/v1/jobs/{job_id}",
                          json={"description": "Leaking kitchen sink and pipe", "budget_aed": 550.0,
                                "currency": "AED", "tax_inclusive": False}, headers=headers)
    assert edited.status_code == 200, edited.text
    assert edited.json()["description"] == "Leaking kitchen sink and pipe"
    assert edited.json()["budget_aed"] == 550.0
    assert edited.json()["status"] == "open"

    bad = client.patch(f"/v1/jobs/{job_id}", json={"description": "x", "currency": "USD"},
                       headers=headers)
    assert bad.status_code == 422 and "currency" in bad.text
    bad_trade = client.patch(f"/v1/jobs/{job_id}", json={"description": "x", "trade_category": "gardening"},
                             headers=headers)
    assert bad_trade.status_code == 422 and "trade_category" in bad_trade.text
