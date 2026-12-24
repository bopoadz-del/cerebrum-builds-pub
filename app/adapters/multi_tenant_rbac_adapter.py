"""multi_tenant_rbac adapter for Handy's customer, contractor and admin roles.

Defines each role's permissions and the record-visibility checks every read
path goes through; product persistence holds users, parties and role
assignments.  Checks are fail-closed: an unknown role or action is refused.
"""

from __future__ import annotations

from .. import rbac

ROLES = ("customer", "contractor", "admin")

PERMISSIONS = {
    "customer": {
        "job.create", "job.edit_own", "job.remove_own", "job.award", "job.mark_done",
        "job.close", "job.cancel", "payment.release", "invoice.read_own", "bid.read_on_own_job",
        "certificate.read_own", "export.own",
    },
    "contractor": {
        "profile.edit_own", "certificate.upload", "bid.place", "bid.edit_own", "bid.withdraw_own",
        "job.start_assigned", "payout.read_own", "invoice.read_own", "export.own",
    },
    "admin": {
        "certificate.review", "certificate.revoke", "job.read_all", "bid.read_all",
        "payment.read_all", "audit.read", "audit.verify", "export.all", "user.manage",
        "job.correct", "invoice.correct", "notification.send", "job.close", "job.cancel",
        "job.start_assigned", "ledger.read", "notification.read",
    },
}


def allowed(role: str, action: str) -> bool:
    return action in PERMISSIONS.get(role, set())


def require_permission(user: dict, action: str) -> tuple[bool, str]:
    for role in user.get("roles", []):
        if allowed(role, action):
            return True, "ok"
    return False, f"the user's roles do not permit {action}"


def can_view_job(conn, user, job) -> bool:
    return rbac.can_view_job(conn, user, job)


def visible_jobs(conn, user) -> list:
    return rbac.visible_jobs(conn, user)


def visible_bids(conn, user) -> list:
    return rbac.visible_bids(conn, user)


def visible_invoices(conn, user) -> list:
    return rbac.visible_invoices(conn, user)


def visible_certificates(conn, user) -> list:
    return rbac.visible_certificates(conn, user)


def audit_admin_override(conn, user, entity_type: str, entity_id: str, context: str = "read") -> None:
    rbac.audit_admin_override(conn, user, entity_type, entity_id, context)
