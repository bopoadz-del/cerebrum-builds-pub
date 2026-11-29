"""Money settings refuse misconfiguration; they never silently run a rate."""

import pytest

from app import health, money, money_settings
from app.money import MoneyError


def test_malformed_rate_env_is_refused_naming_the_variable(monkeypatch):
    monkeypatch.setenv("PLATFORM_RATE_PLATFORM_COMMISSION", "30%")
    with pytest.raises(MoneyError) as caught:
        money.rate("platform_commission")
    assert "PLATFORM_RATE_PLATFORM_COMMISSION" in str(caught.value)


def test_percent_style_rate_is_out_of_bounds_and_refused(monkeypatch):
    monkeypatch.setenv("PLATFORM_RATE_PLATFORM_COMMISSION", "30")
    with pytest.raises(MoneyError) as caught:
        money.commission_split("100.00")
    assert "PLATFORM_RATE_PLATFORM_COMMISSION" in str(caught.value)


def test_absent_rate_falls_back_to_the_declared_product_setting(monkeypatch):
    monkeypatch.delenv("PLATFORM_RATE_PLATFORM_COMMISSION", raising=False)
    split = money.commission_split("100.00")
    assert split["platform_commission_aud"] == "30.00"
    assert split["contractor_payout_aud"] == "70.00"


def test_malformed_tax_rate_is_refused_not_silently_accepted(monkeypatch):
    monkeypatch.setenv("PLATFORM_TAX_RATE", "10%")
    with pytest.raises(ValueError) as caught:
        money_settings.tax_rate()
    assert "10%" in str(caught.value)


def test_health_names_a_missing_platform_token(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.delenv("PLATFORM_TOKEN", raising=False)
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    credential = [item for item in body["checks"] if item["name"] == "credentials"][0]
    assert credential["ok"] is False
    assert "PLATFORM_TOKEN" in credential["detail"]
