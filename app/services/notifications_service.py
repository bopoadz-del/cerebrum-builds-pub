"""Event notices and administrator notices: plain words, stored before sending, never an address from a request."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.config import settings
from app.config import policy
from app.core.errors import AppError, not_found, unavailable
from app.integrations import notification_adapter, rbac_adapter, user_auth_adapter


def _plain_person(user_id: str) -> dict[str, Any] | None:
    person = user_auth_adapter.person_by_id(user_id)
    if person is None or bool(person.get("blocked")):
        return None
    return person


def _recipients_by_role(customer_id: str, roles: tuple[str, ...], exclude_id: str | None = None) -> list[dict[str, Any]]:
    wanted = set(roles)
    people = rbac_adapter.people_in_customer(customer_id)
    found = []
    for person in people:
        if person.get("id") == exclude_id:
            continue
        if person.get("role") not in wanted:
            continue
        if bool(person.get("blocked")):
            continue
        found.append(person)
    return found


def _raise_for_person(
    customer_id: str,
    person: dict[str, Any],
    kind: str,
    subject: str,
    message: str,
    *,
    wait_seconds: float = 0.4,
) -> dict[str, Any] | None:
    try:
        return notification_adapter.raise_notice(
            customer_id,
            person["id"],
            kind,
            message,
            subject,
            to_email=person.get("email"),
            wait_seconds=wait_seconds,
        )
    except Exception:  # noqa: BLE001 - a notice must never undo the work that raised it
        return None


def notify_inspection_refused(customer_id: str, pour_reference: str, reason: str, raiser_id: str, actor_id: str) -> None:
    if not raiser_id or raiser_id == actor_id:
        return
    person = _plain_person(raiser_id)
    if person is None:
        return
    subject = "Inspection request refused"
    message = (
        f"The inspection request for pour {pour_reference} was refused: {reason}. "
        "Please review the refusal and raise a new inspection request when the work is ready."
    )
    _raise_for_person(customer_id, person, "inspection_refused", subject, message)


def notify_removal_waiting(customer_id: str, pour_reference: str, element: str, requester_id: str) -> None:
    subject = "Formwork removal request waiting"
    message = (
        f"A formwork removal request for element {element} on pour {pour_reference} is waiting for a decision. "
        "Please review it and approve or refuse it."
    )
    for person in _recipients_by_role(customer_id, policy.REMOVAL_APPROVER_ROLES, exclude_id=requester_id):
        _raise_for_person(customer_id, person, "removal_waiting", subject, message)


def notify_break_below_strength(customer_id: str, pour_reference: str, actor_id: str) -> None:
    subject = "Cylinder break below required strength"
    message = (
        f"A cylinder break on pour {pour_reference} was recorded below the required strength. "
        "A non-conformance has been raised; please review it and close it out."
    )
    for person in _recipients_by_role(
        customer_id,
        ("owner", "quality_manager"),
        exclude_id=actor_id,
    ):
        _raise_for_person(customer_id, person, "break_below_strength", subject, message)


def notify_ncr_raised(customer_id: str, pour_reference: str, requirement: str, raiser_id: str) -> None:
    subject = "Non-conformance raised"
    message = (
        f"A non-conformance was raised on pour {pour_reference} against the requirement: {requirement}. "
        "Please review it and close it out with the corrective action."
    )
    for person in _recipients_by_role(
        customer_id,
        ("owner", "quality_manager"),
        exclude_id=raiser_id,
    ):
        _raise_for_person(customer_id, person, "ncr_raised", subject, message)


def notify_ncr_closed(customer_id: str, pour_reference: str, actor_id: str, raiser_id: str | None) -> None:
    subject = "Non-conformance closed"
    message = (
        f"The non-conformance on pour {pour_reference} has been closed. "
        "No further action is needed."
    )
    people: list[dict[str, Any]] = []
    if raiser_id and raiser_id != actor_id:
        person = _plain_person(raiser_id)
        if person is not None:
            people.append(person)
    people.extend(_recipients_by_role(customer_id, ("owner", "quality_manager"), exclude_id=actor_id))
    seen: set[str] = set()
    for person in people:
        if person["id"] in seen:
            continue
        seen.add(person["id"])
        _raise_for_person(customer_id, person, "ncr_closed", subject, message)


def notify_password_reset(customer_id: str, user_id: str, email: str, token: str) -> dict[str, Any]:
    base = settings.public_base_url().rstrip("/")
    link = f"{base}/#reset={quote(token, safe='')}"
    subject = "Reset your CON101 password"
    message = (
        f"A password reset was requested for your CON101 account. Open this link to choose a new password: {link}\n"
        "The link works once and expires soon. If you did not ask for it, ignore this message."
    )
    return notification_adapter.raise_notice(
        customer_id,
        user_id,
        "password_reset",
        message,
        subject,
        to_email=email,
        wait_seconds=0.8,
    )


def notify_admin(
    customer_id: str,
    recipient_id: str,
    kind: str,
    subject: str,
    message: str,
) -> dict[str, Any]:
    person = user_auth_adapter.person_by_id(recipient_id)
    if person is None or person.get("customer") != customer_id:
        raise not_found("User not found")
    if bool(person.get("blocked")):
        raise AppError(409, "That account is closed and cannot receive a notice")
    result = notification_adapter.raise_notice(
        customer_id,
        recipient_id,
        kind,
        message,
        subject,
        to_email=person.get("email"),
        wait_seconds=0.8,
    )
    if result.get("error") and not result.get("notice_id"):
        raise unavailable(str(result.get("error")))
    return result


def send_admin_notice(
    principal: Any,
    recipient_id: str,
    kind: str,
    subject: str,
    message: str,
) -> dict[str, Any]:
    from app.core import roles
    from app.core.auth import require_permission

    person = user_auth_adapter.person_by_id(recipient_id)
    if person is None or person.get("customer") != principal.customer_id:
        raise not_found("User not found")
    require_permission(principal, roles.NOTIFICATION_ADMIN)
    return notify_admin(
        principal.customer_id,
        recipient_id,
        kind,
        subject,
        message,
    )


def enable_for_new_user(customer_id: str, user_id: str, email: str) -> dict[str, Any]:
    return notification_adapter.enable_stored_channel(customer_id, user_id, email)


def list_my_notices(customer_id: str, user_id: str) -> dict[str, Any]:
    result = notification_adapter.list_notices(customer_id, user_id)
    notices = []
    for notice in result.get("notices") or []:
        deliveries = notice.get("deliveries") or {}
        sent_at = None
        failed_at = None
        failed_reason = None
        for delivery in deliveries.values():
            if not isinstance(delivery, dict):
                continue
            if delivery.get("sent_at") and sent_at is None:
                sent_at = delivery.get("sent_at")
            if delivery.get("failed_at") and failed_at is None:
                failed_at = delivery.get("failed_at")
                failed_reason = delivery.get("why")
        state = notice.get("state")
        receipt = notification_adapter.latest_receipt(customer_id, notice.get("notice_id") or "")
        if receipt and notice.get("state") == "recorded":
            state = receipt.get("new_value") or state
            if state == "sent":
                sent_at = receipt.get("changed_at")
                failed_at = None
                failed_reason = None
            elif state == "failed":
                failed_at = receipt.get("changed_at")
                failed_reason = receipt.get("reason") or "the email provider did not take the message"
                sent_at = None
        notices.append(
            {
                "notice_id": notice.get("notice_id"),
                "person_id": notice.get("person_id"),
                "kind": notice.get("kind"),
                "subject": notice.get("subject"),
                "message": notice.get("message"),
                "raised_at": notice.get("raised_at"),
                "state": state,
                "read": bool(notice.get("read")),
                "read_at": notice.get("read_at"),
                "sent_at": sent_at,
                "failed_at": failed_at,
                "failed_reason": failed_reason,
                "deliveries": deliveries,
            }
        )
    unread = result.get("unread")
    if unread is None:
        unread = sum(1 for notice in notices if not notice["read"])
    return {"notices": notices, "unread_count": int(unread)}


def retry_open(customer_id: str) -> dict[str, int]:
    result = notification_adapter.send_open(customer_id)
    return {
        "sent": int(result.get("sent") or 0),
        "failed": int(result.get("failed") or 0),
        "open": int(result.get("open") or 0),
    }


def switch_preference(customer_id: str, user_id: str, channel: str, enabled: bool) -> dict[str, Any]:
    return notification_adapter.set_preferences(customer_id, user_id, channel, enabled)
