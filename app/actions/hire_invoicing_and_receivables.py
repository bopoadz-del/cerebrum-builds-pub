"""GST-separated hire invoicing, payments and per-customer statement."""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict

from app import formulas, money_settings, store, tenancy
from app.actions._support import refusal, success

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "hire_invoicing_and_receivables"
ENTITY = "hire_invoicing_and_receivables"
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}


def _amount(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    subtotal = _amount(data.get("subtotal"))
    total = _amount(data.get("total"))
    paid = _amount(data.get("amount_paid"))
    gst = data.get("gst_amount")
    if gst is None and subtotal:
        try:
            gst = formulas.gst(subtotal)["value"]
        except money_settings.MoneySettingMissing:
            gst = None
    if total == 0 and subtotal:
        total = subtotal + _amount(gst)
    balance = total - paid
    due = data.get("due_date")
    overdue = False
    if due and balance > 0:
        try:
            overdue = _dt.date.fromisoformat(str(due)[:10]) < _dt.date.today()
        except ValueError:
            overdue = False
    tenant = tenancy.current_tenant() or tenancy.DEFAULT_TENANT
    statement = [
        row for row in store.list_all(ENTITY, tenant_id=tenant)
        if str(row.get("customer_id") or "") == str(data.get("customer_id") or "")
    ]
    return success(
        CAPABILITY_ID, data,
        invoice_number=data.get("invoice_number") or data.get("reference"),
        gst_amount=gst,
        total=total,
        balance_due=balance,
        overdue=overdue,
        statement_count=len(statement),
        currency=money_settings.currency(),
    )
