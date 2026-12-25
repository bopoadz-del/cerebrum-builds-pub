"""Console floor adapter: capability descriptor shape, authority label and language direction."""
from __future__ import annotations

PRODUCT = "Building Maintenance Platform — Dubai"
VERSION = "1.0.0"
AUTHORITY_LABEL = "Recorded records only — no payment or money is moved by this product"
MISSING_FIGURE = "—"

CAPABILITIES = [
    {"id": "accounts_and_sign_in", "name": "Accounts and sign-in", "routes": ["POST /users", "POST /auth/login", "POST /auth/logout", "POST /auth/change-password", "POST /auth/forgot-password", "POST /tenants", "POST /admin/users", "POST /owners/{owner_id}/users", "POST /contractors/{contractor_id}/users", "POST /users/{user_id}/close", "GET /users"]},
    {"id": "owner_tenant_isolation", "name": "Owner and tenant isolation", "routes": ["GET /owners", "GET /buildings", "GET /work-orders", "GET /invoices", "GET /reports", "GET /audit"]},
    {"id": "buildings_and_owners_register", "name": "Buildings and owners register", "routes": ["POST /owners", "POST /buildings", "GET /buildings/{building_id}", "PATCH /buildings/{building_id}", "POST /assets"]},
    {"id": "work_order_lifecycle", "name": "Work order lifecycle", "routes": ["POST /work-orders", "POST /work-orders/{work_order_id}/assign-technician", "POST /work-orders/{work_order_id}/assign-contractor", "POST /work-orders/{work_order_id}/complete", "POST /work-orders/{work_order_id}/transition"]},
    {"id": "work_order_photos_and_files", "name": "Work order photos and files", "routes": ["POST /work-orders/{work_order_id}/photos", "GET /files/{file_id}"]},
    {"id": "contractor_licences_and_insurance", "name": "Contractor licences and insurance", "routes": ["POST /contractors", "POST /contractors/{contractor_id}/covers", "GET /contractors/{contractor_id}/covers", "POST /contractors/{contractor_id}/required-covers", "GET /contractors/running-out"]},
    {"id": "spare_parts_in_two_stores", "name": "Spare parts in two stores", "routes": ["POST /parts", "POST /stores", "POST /stock/levels", "POST /stock/issues", "POST /stock/returns", "POST /stock/adjustments", "GET /stock/position"]},
    {"id": "cost_and_budget_excel_import", "name": "Cost and budget Excel import", "routes": ["POST /imports/mappings", "POST /imports/costs", "POST /imports/budgets", "POST /imports/corrections", "POST /budgets/{budget_id}/lock", "POST /budgets/{budget_id}/new-version", "POST /budgets/commitments"]},
    {"id": "budget_vs_actual_by_building", "name": "Budget versus actual by building", "routes": ["GET /budget-vs-actual", "GET /budgets/{budget_id}/position", "POST /budget-alerts/check"]},
    {"id": "owner_invoicing_with_vat", "name": "Owner invoicing with VAT", "routes": ["POST /invoices", "GET /invoices", "GET /invoices/{invoice_id}", "POST /invoices/{invoice_id}/issue", "POST /invoices/{invoice_id}/cancel"]},
    {"id": "monthly_owner_report", "name": "Monthly owner report", "routes": ["POST /reports", "GET /reports", "GET /reports/{report_id}"]},
    {"id": "email_alerts", "name": "Email alerts", "routes": ["POST /notifications", "GET /notifications", "POST /alerts/run", "POST /worker/run"]},
    {"id": "manager_plain_language_qa", "name": "Manager plain-language QA", "routes": ["POST /qa/ask"]},
    {"id": "audit_trail", "name": "Tamper-evident audit trail", "routes": ["GET /audit", "GET /audit/verify"]},
    {"id": "record_corrections_with_history", "name": "Corrections with history", "routes": ["POST /owners/{owner_id}/corrections", "POST /buildings/{building_id}/corrections", "POST /work-orders/{work_order_id}/corrections", "POST /invoices/{invoice_id}/corrections", "POST /contractors/{contractor_id}/covers/{cover_id}/corrections", "POST /imports/corrections"]},
]


def capability_descriptor() -> dict:
    caps = [{**cap, "kind": "api"} for cap in CAPABILITIES]
    return {
        "capabilities": caps,
        "product": PRODUCT,
        "version": VERSION,
        "authority_label": AUTHORITY_LABEL,
        "message": f"Figures not held in the product's records are shown as {MISSING_FIGURE}.",
    }


def direction_for(language: str | None) -> str:
    return "rtl" if (language or "").lower().startswith("ar") else "ltr"


def figure(value):
    return MISSING_FIGURE if value is None or value == "" else value
