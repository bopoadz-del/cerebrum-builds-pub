"""Quotes and invoices generated from a booking.

SCOPE
  READS  the request payload, app.money_settings, the kernel tax/gross definitions
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a typed tax rate, a default currency, or a money figure invented when
         the operator/booking has not supplied it (the document says WITHHELD
         and carries no number)

Every figure in the document names the layer it came from: the quoted price is
the booking's own record, tax and gross total are kernel formula outputs, and
the deposit is the operator's configured rate applied to the quoted price.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app import formulas, money_settings

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "quotes_and_invoices"
ENTITY = "quotes_and_invoices"
BLOCK_IDS = []

TAX_KEY = "universal:tax_amount_v1"
GROSS_KEY = "universal:gross_from_net_v1"


def _money(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _withheld(exc: Exception) -> str:
    return "withheld: %s" % exc


def _booking_from(repo: Any, booking_id: Any) -> Dict[str, Any]:
    """The booking the document is generated from, when the tenant has it."""
    if repo is None or booking_id in (None, "") or not hasattr(repo, "bookings"):
        return {}
    try:
        for row in repo.bookings():
            if str(row.get("id")) == str(booking_id):
                return row
    except Exception:
        return {}
    return {}


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    booking = _booking_from(repo, data.get("booking_id"))
    customer: Dict[str, Any] = {}
    if booking and hasattr(repo, "customer"):
        try:
            customer = repo.customer(booking.get("customer_id")) or {}
        except Exception:
            customer = {}
    # A document generated from a booking carries the booking's own service,
    # rooms, price and customer; the caller may correct any of them.
    customer_id = data.get("customer_id") or booking.get("customer_id")
    service = data.get("service") or booking.get("service")
    rooms = data.get("rooms") if data.get("rooms") is not None else booking.get("rooms")
    treatment = str(data.get("tax_treatment") or "exclusive")
    if treatment not in ("exclusive", "none"):
        return {"ok": False, "error": "tax_treatment must be one of: exclusive, none"}

    document_type = str(data.get("document_type") or "quote")
    if document_type not in ("quote", "invoice"):
        return {"ok": False, "error": "document_type must be one of: quote, invoice"}

    price = _money(data.get("price"))
    price_source = "caller:price" if price is not None else ""
    if price is None:
        price = _money(booking.get("price"))
        if price is not None:
            price_source = "booking:" + str(data.get("booking_id") or "") + ":price"
    price_status = "from the booking" if price is not None else \
        "withheld: the booking carries no quoted price"

    currency: Optional[str] = None
    currency_status = "withheld: no currency declared"
    try:
        currency = money_settings.currency()
        currency_status = "declared"
    except money_settings.MoneySettingMissing as exc:
        currency_status = _withheld(exc)

    authority: List[Dict[str, str]] = []

    tax_amount: Optional[float] = None
    tax_status = "not_charged"
    total: Optional[float] = None
    total_status = "withheld: no quoted price"
    applied_rate: Optional[float] = None

    if price is not None:
        if treatment == "none":
            applied_rate = 0.0
            tax_amount = 0.0
            tax_status = "not charged (operator treats this document as untaxed)"
            total = round(price, 2)
            total_status = "equals the quoted price (no tax)"
        else:
            try:
                applied_rate = money_settings.tax_rate()
            except money_settings.MoneySettingMissing as exc:
                tax_status = _withheld(exc)
                total_status = _withheld(exc)
            else:
                taxed = formulas.evaluate(
                    TAX_KEY, {"net_amount": price, "tax_rate": applied_rate}
                )
                tax_amount = round(float(taxed["value"]), 2)
                tax_status = "charged at the operator's rate"
                authority.append({"figure": "tax_amount", "source": taxed["source"]})
                grossed = formulas.evaluate(
                    GROSS_KEY, {"net_amount": price, "tax_rate": applied_rate}
                )
                total = round(float(grossed["value"]), 2)
                total_status = "tax-inclusive total at the operator's rate"
                authority.append({"figure": "total", "source": grossed["source"]})

    if price is not None:
        authority.insert(0, {"figure": "subtotal",
                             "source": price_source or "caller:price"})

    deposit: Optional[float] = None
    deposit_status = "not_configured"
    deposit_rate: Optional[float] = None
    if price is not None:
        try:
            deposit_rate = money_settings.rate("deposit")
        except money_settings.MoneySettingMissing as exc:
            deposit_status = _withheld(exc)
        else:
            deposit = round(price * deposit_rate, 2)
            deposit_status = "charged at the operator's configured deposit rate"
            authority.append(
                {"figure": "deposit", "source": "setting:PLATFORM_RATE_DEPOSIT"}
            )
    else:
        deposit_status = "withheld: the booking carries no quoted price"

    record = {
        "booking_id": data.get("booking_id"),
        "customer_id": customer_id,
        "service": service,
        "rooms": rooms,
        "price": price,
        "tax_treatment": treatment,
        "tax_amount": tax_amount,
        "total": total,
        "deposit": deposit,
        "document_type": document_type,
        "currency": currency,
    }
    document = {
        "type": document_type,
        "booking_id": data.get("booking_id"),
        "customer_id": customer_id,
        "customer_name": customer.get("full_name"),
        "service_address": customer.get("service_address"),
        "service": service,
        "rooms": rooms,
        "currency": currency,
        "currency_status": currency_status,
        "subtotal": price,
        "subtotal_status": price_status,
        "tax_treatment": treatment,
        "tax_rate": applied_rate,
        "tax_amount": tax_amount,
        "tax_status": tax_status,
        "total": total,
        "total_status": total_status,
        "deposit": deposit,
        "deposit_rate": deposit_rate,
        "deposit_status": deposit_status,
        "authority": authority,
        "booking_source": ("booking:" + str(data.get("booking_id"))) if booking else None,
    }
    return {"ok": True, "record": record, "document": document,
            "generated_from_booking": bool(booking)}
