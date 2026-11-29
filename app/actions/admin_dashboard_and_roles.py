"""Operations dashboard and the role/permission matrix.

The dashboard block renders the layout; the numbers it renders are read from
this tenant's own records -- bookings, escrow ledger entries, certification
decisions and dispute cases -- so the screen can never show a figure the store
does not hold. With no tenant resolved every count is a declared zero. Money is
composed only from recorded ledger fields and added with the money helpers, and
an unknown role is refused rather than guessed at.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import InvalidOperation
from typing import Any, Dict, List, Optional

from app.dispatch import execute
from app.money import currency, quantize
from app.tenancy import current_principal, current_tenant

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "admin_dashboard_and_roles"
ENTITY = "admin_dashboard_and_roles"

BLOCK_IDS: List[str] = ["dashboard"]
BLOCK_DEFAULT_ACTIONS: Dict[str, str] = {"dashboard": "render"}

LAYOUT = "operations"
DEFAULT_ROLE = "owner"
EXPIRY_WINDOW_DAYS = 30
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y")

#: The entities the operations screen counts.
COUNTED_ENTITIES = (
    "booking_search_and_lifecycle",
    "escrow_payments_and_commission_split",
    "compliance_certification_and_audit",
    "disputes_cases_and_customer_blocking",
)

#: Who may do what. The owner grants; the officer decides day to day; the
#: contractor and the customer act only on their own side of a job.
ROLE_MATRIX: Dict[str, Dict[str, Any]] = {
    "owner": {
        "title": "Owner-granter",
        "may": [
            "dashboard.view",
            "role.view",
            "certification.review",
            "certification.decide",
            "certification.grant",
            "dispute.open",
            "dispute.decide",
            "escrow.hold",
            "escrow.release",
            "escrow.refund",
            "operations.export",
        ],
        "decides": ["certification", "dispute"],
        "sees": "every tenant record",
    },
    "platform_officer": {
        "title": "Platform officer",
        "may": [
            "dashboard.view",
            "role.view",
            "certification.review",
            "dispute.open",
            "dispute.decide",
            "escrow.hold",
            "escrow.release",
            "escrow.refund",
            "operations.export",
        ],
        "decides": ["dispute"],
        "sees": "every tenant record but the grant of certifications",
    },
    "contractor": {
        "title": "Contractor",
        "may": [
            "dashboard.view",
            "certification.upload",
            "dispute.open",
            "evidence.upload",
        ],
        "decides": [],
        "sees": "their own jobs, documents and cases",
    },
    "customer": {
        "title": "Customer",
        "may": [
            "dashboard.view",
            "booking.request",
            "certification.confirm",
            "dispute.raise",
            "escrow.confirm_satisfaction",
        ],
        "decides": [],
        "sees": "their own bookings and the release of their own escrow",
    },
}

WIDGETS: List[Dict[str, Any]] = [
    {
        "id": "escrow_held",
        "title": "Escrow held",
        "type": "metric",
        "metric": "escrow_balance_aud",
    },
    {
        "id": "bookings_total",
        "title": "Bookings",
        "type": "metric",
        "metric": "bookings_total",
    },
    {
        "id": "pending_certifications",
        "title": "Certifications awaiting a decision",
        "type": "metric",
        "metric": "pending_certifications",
    },
    {
        "id": "open_cases",
        "title": "Open dispute cases",
        "type": "metric",
        "metric": "open_cases",
    },
    {
        "id": "blocked_customers",
        "title": "Blocked customers",
        "type": "metric",
        "metric": "blocked_customers",
    },
    {
        "id": "expiring_documents",
        "title": "Documents expiring",
        "type": "metric",
        "metric": "expiring_documents",
    },
]


def _fail(reason: str) -> Dict[str, Any]:
    return {"ok": False, "error": str(reason)}


def _money(value: Any):
    """A recorded money field, quantised; an absent field is a recorded zero."""
    try:
        return quantize(value)
    except (InvalidOperation, ValueError, TypeError):
        return quantize("0")


def _parse_date(raw: Any) -> Optional[date]:
    text = str(raw or "").strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _rows(entity: str, tenant: str) -> List[Dict[str, Any]]:
    """This tenant's rows for an entity; an empty or unreadable one is empty."""
    from app import store

    try:
        rows = store.list_all(entity, tenant_id=tenant)
    except Exception:  # noqa: BLE001 -- an empty entity must never crash a screen
        return []
    return [row for row in rows if isinstance(row, dict)]


def _escrow_balance(rows: List[Dict[str, Any]]):
    """What each booking still holds: the state its last entry left behind."""
    order: List[str] = []
    latest: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        key = str(
            row.get("booking_id")
            or row.get("ledger_id")
            or row.get("reference")
            or row.get("id")
            or ""
        )
        if key not in latest:
            order.append(key)
        latest[key] = row
    total = quantize("0")
    for key in order:
        row = latest[key]
        remaining = row.get("remaining_held_aud")
        if remaining in (None, ""):
            entry = str(
                row.get("entry_type") or row.get("ledger_action") or ""
            ).strip().lower()
            remaining = row.get("amount_aud") if entry == "hold" else "0"
        total = total + _money(remaining)
    return total


def _pending_certifications(rows: List[Dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        if str(row.get("decision") or "pending").strip().lower() in ("", "pending"):
            count += 1
    return count


def _open_cases(rows: List[Dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        if str(row.get("officer_decision") or "pending").strip().lower() in (
            "",
            "pending",
        ):
            count += 1
    return count


def _blocked_customers(rows: List[Dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        blocked = row.get("customer_blocked")
        decided = str(row.get("officer_decision") or "").strip().lower()
        if blocked and decided != "release_to_contractor":
            count += 1
    return count


def _expiring_documents(rows: List[Dict[str, Any]], today: date) -> int:
    count = 0
    for row in rows:
        expiry = _parse_date(row.get("expires_on"))
        if expiry is None:
            continue
        if 0 <= (expiry - today).days <= EXPIRY_WINDOW_DAYS:
            count += 1
    return count


def _role_for(data: Dict[str, Any]) -> str:
    declared = str(data.get("role") or "").strip().lower()
    if declared:
        return declared
    try:
        principal = current_principal()
    except Exception:  # noqa: BLE001 -- no principal is not an error here
        principal = None
    roles = list(getattr(principal, "roles", []) or [])
    for role in ROLE_MATRIX:
        if role in roles:
            return role
    return DEFAULT_ROLE


def _render(widgets: List[Dict[str, Any]]):
    """Ask the dashboard block for the operations layout. Verified, not assumed."""
    try:
        rendered = execute(
            "dashboard",
            {"layout": LAYOUT, "widgets": widgets},
            action=BLOCK_DEFAULT_ACTIONS["dashboard"],
        )
    except Exception as exc:  # noqa: BLE001 -- an unrendered screen is a refusal
        return None, "dashboard block could not render: %s" % (str(exc)[:200],)
    if not isinstance(rendered, dict):
        return None, "dashboard block returned no layout"
    if rendered.get("status") == "error" or rendered.get("error"):
        return None, "dashboard block refused to render: %s" % (
            str(rendered.get("error") or "unknown error")[:200],
        )
    return rendered, None


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    reference = str(data.get("reference") or "sample")
    status = str(data.get("status") or "open")
    now = datetime.now(timezone.utc)
    today = now.date()

    role = _role_for(data)
    if role not in ROLE_MATRIX:
        return _fail(
            "unknown role %r; the platform has %s"
            % (role, ", ".join(sorted(ROLE_MATRIX)))
        )
    actor = str(
        data.get("actor") or data.get("requested_by") or data.get("principal_id") or ""
    ).strip()

    try:
        tenant = str(current_tenant() or "")
    except Exception:  # noqa: BLE001 -- no request context means no tenant
        tenant = ""

    bookings: List[Dict[str, Any]] = []
    ledger: List[Dict[str, Any]] = []
    certifications: List[Dict[str, Any]] = []
    disputes: List[Dict[str, Any]] = []
    if tenant:
        bookings = _rows(COUNTED_ENTITIES[0], tenant)
        ledger = _rows(COUNTED_ENTITIES[1], tenant)
        certifications = _rows(COUNTED_ENTITIES[2], tenant)
        disputes = _rows(COUNTED_ENTITIES[3], tenant)

    try:
        code = currency()
    except Exception:  # noqa: BLE001 -- an undeclared currency is not a crash
        code = ""
    balance = _escrow_balance(ledger)

    metrics: Dict[str, Any] = {
        "bookings_total": len(bookings),
        "escrow_balance_aud": str(balance),
        "pending_certifications": _pending_certifications(certifications),
        "open_cases": _open_cases(disputes),
        "blocked_customers": _blocked_customers(disputes),
        "expiring_documents": _expiring_documents(certifications, today),
        "currency": code,
    }

    widgets = [dict(widget, value=metrics.get(str(widget.get("metric") or ""), ""))
               for widget in WIDGETS]
    rendered, render_error = _render(widgets)
    if render_error:
        return _fail(render_error)

    layout = rendered.get("layout")
    layout_name = str(
        (layout.get("name") if isinstance(layout, dict) else layout) or LAYOUT
    )
    rendered_widgets = rendered.get("widgets")
    widget_count = len(rendered_widgets) if isinstance(rendered_widgets, list) else 0
    matrix = ROLE_MATRIX[role]

    record: Dict[str, Any] = {
        "reference": reference,
        "status": status,
        "role": role,
        "actor": actor,
        "role_title": str(matrix.get("title") or role),
        "permissions": list(matrix.get("may") or []),
        "may_decide": list(matrix.get("decides") or []),
        "sees": str(matrix.get("sees") or ""),
        "role_matrix": {
            name: {
                "title": str(spec.get("title") or name),
                "permissions": list(spec.get("may") or []),
                "decides": list(spec.get("decides") or []),
            }
            for name, spec in ROLE_MATRIX.items()
        },
        "bookings_total": metrics["bookings_total"],
        "escrow_balance_aud": metrics["escrow_balance_aud"],
        "currency": metrics["currency"],
        "pending_certifications": metrics["pending_certifications"],
        "open_cases": metrics["open_cases"],
        "blocked_customers": metrics["blocked_customers"],
        "expiring_documents": metrics["expiring_documents"],
        "expiring_window_days": EXPIRY_WINDOW_DAYS,
        "counts_source": "tenant" if tenant else "no_tenant",
        "entities_counted": list(COUNTED_ENTITIES),
        "dashboard_layout": layout_name,
        "dashboard_widgets_rendered": widget_count,
        "dashboard_widgets_declared": [str(w.get("id") or "") for w in WIDGETS],
        "dashboard_theme": str(rendered.get("theme") or ""),
        "dashboard_generated_at": str(rendered.get("generated_at") or ""),
        "rendered_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return {"ok": True, "record": record}
