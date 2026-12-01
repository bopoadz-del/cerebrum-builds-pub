"""Role-based permission model for the five contract roles.

The client reviewer is external-facing: it may read and sign off issued
certificates, and nothing else. Roles not listed here are refused outright.
"""

from __future__ import annotations

from typing import Dict, List, Set

CONTRACTS_MANAGER = "contracts_manager"
QUANTITY_SURVEYOR = "quantity_surveyor"
SITE_ENGINEER = "site_engineer"
FINANCE = "finance"
CLIENT_REVIEWER = "client_reviewer"

ROLES: List[str] = [
    CONTRACTS_MANAGER, QUANTITY_SURVEYOR, SITE_ENGINEER, FINANCE, CLIENT_REVIEWER,
]

ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    CONTRACTS_MANAGER: {
        "read", "create_certificate", "submit_certificate", "review_certificate",
        "certify_certificate", "record_payment", "configure_contract",
        "record_extension_of_time", "release_retention", "review_signoff",
    },
    QUANTITY_SURVEYOR: {
        "read", "create_certificate", "submit_certificate", "measure_works",
    },
    SITE_ENGINEER: {"read", "measure_works", "submit_measurement"},
    FINANCE: {"read", "record_payment", "release_retention"},
    CLIENT_REVIEWER: {"read_issued_certificates", "review_signoff"},
}


def role_known(role: str) -> bool:
    return str(role) in ROLE_PERMISSIONS


def permissions_for(role: str) -> Set[str]:
    return set(ROLE_PERMISSIONS.get(str(role), set()))


def is_allowed(role: str, permission: str) -> bool:
    if not role_known(role):
        return False
    if not permission:
        return False
    return str(permission) in ROLE_PERMISSIONS[str(role)]


def visible_scope(role: str) -> str:
    if role == CLIENT_REVIEWER:
        return "issued_certificates"
    if role_known(role):
        return "single_contract"
    return "none"
