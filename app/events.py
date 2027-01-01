"""The product's own events raise the notices people are told about.

Every notice goes only to an address the product already holds (a customer's held e-mail, a staff account's e-mail),
says in words what happened and what to do, and links to the product's own address from PLATFORM_BASE_URL. A failure
in a notice never rolls back the business act that raised it.
"""

from __future__ import annotations

from . import config_store, notifications, store


def _link() -> str:
    base = config_store.base_url()
    return f" Open HireDesk at {base}/" if base else ""


def _customer_address(shop_id: str, customer_id: str) -> str | None:
    rows = store.get().read("customers", {"shop_id": shop_id, "customer_id": customer_id}, limit=1)
    if not rows:
        return None
    return notifications.held_email(rows[0].get("email"))


def _staff_address(shop_id: str, user_id: str, *, include_closed: bool = False) -> str | None:
    """The held e-mail of a staff member of this shop; a closed account only when the notice is about its closure."""
    query = {"shop_id": shop_id, "user_id": user_id}
    if not include_closed:
        query["state"] = "active"
    rows = store.get().read("staff", query, limit=1)
    if not rows:
        return None
    return notifications.held_email(rows[0].get("email"))


def _manager_addresses(shop_id: str) -> list[str]:
    rows = store.get().read("staff", {"shop_id": shop_id, "role": "manager", "state": "active"})
    out = []
    for row in rows:
        address = notifications.held_email(row.get("email"))
        if address and address not in out:
            out.append(address)
    return out


def _raise(shop_id: str, address: str | None, kind: str, subject: str, message: str) -> bool:
    if not address:
        return False
    try:
        notifications.send_notice(shop_id, address, kind, subject, message + _link())
        return True
    except Exception:  # noqa: BLE001 - a notice never undoes what raised it
        return False


def customer_notice(shop_id: str, customer_id: str, kind: str, subject: str, message: str) -> bool:
    return _raise(shop_id, _customer_address(shop_id, customer_id), kind, subject, message)


def staff_notice(shop_id: str, user_id: str, kind: str, subject: str, message: str,
                 *, include_closed: bool = False) -> bool:
    return _raise(shop_id, _staff_address(shop_id, user_id, include_closed=include_closed), kind, subject, message)


def managers_notice(shop_id: str, kind: str, subject: str, message: str) -> int:
    sent = 0
    for address in _manager_addresses(shop_id):
        if _raise(shop_id, address, kind, subject, message):
            sent += 1
    return sent


# ---------- the events themselves ----------

def booking_made(shop_id: str, booking: dict, customer_name: str, tool_number: str) -> None:
    customer_notice(
        shop_id, booking["customer_id"], "booking_made", f"Booking made for tool {tool_number}",
        f"Hello {customer_name}, your booking for tool {tool_number} from {booking['from_date']} to {booking['to_date']} "
        f"is made. The deposit of {booking['deposit']} is to be paid at the counter before the tool is handed out.",
    )


def booking_cancelled(shop_id: str, booking: dict, customer_name: str, tool_number: str, deposit_state: str) -> None:
    refund = "Any deposit taken is given back in full at the counter." if deposit_state == "refunded" else "No deposit was taken."
    customer_notice(
        shop_id, booking["customer_id"], "booking_cancelled", f"Booking called off for tool {tool_number}",
        f"Hello {customer_name}, your booking for tool {tool_number} from {booking['from_date']} to {booking['to_date']} "
        f"has been called off. {refund}",
    )


def tool_handed_out(shop_id: str, booking: dict, customer_name: str, tool_number: str, to_date) -> None:
    customer_notice(
        shop_id, booking["customer_id"], "hand_out", f"Tool {tool_number} handed out",
        f"Hello {customer_name}, tool {tool_number} has been handed out to you. It is booked to be back with the shop "
        f"by the end of {to_date}. A late day after that date costs one day's hire price.",
    )


def tool_returned_settled(shop_id: str, booking: dict, customer_name: str, tool_number: str, figures: dict) -> None:
    customer_notice(
        shop_id, booking["customer_id"], "return_settled", f"Tool {tool_number} returned: deposit settled",
        f"Hello {customer_name}, tool {tool_number} has come back and your deposit has been settled. "
        f"Charges taken from the deposit (late days and approved damage): {figures['charges']}. "
        f"GST of {figures['total_gst']} is added on top and shown as its own line, held apart. "
        f"Given back to you: {figures['deposit_returned']}. "
        + (f"Still owed by you: {figures['shortfall_owed']}; please pay it at the counter." if figures['shortfall_owed'] != "0.00"
           else "Nothing more is owed.")
        + " The return receipt was issued with this settlement. Money is recorded here, not moved.",
    )


def damage_awaiting_approval(shop_id: str, damage: dict, tool_number: str) -> int:
    return managers_notice(
        shop_id, "damage_awaiting_approval", f"Damage charge on tool {tool_number} waits for your approval",
        f"A damage charge of {damage['cost']} has been written by workshop staff on tool {tool_number}. "
        "Please sign in and approve, reject or withdraw the charge so the deposit can be settled.",
    )


def damage_decided(shop_id: str, damage: dict, tool_number: str, outcome: str) -> None:
    staff_notice(
        shop_id, damage["created_by"], "damage_decided", f"Damage charge on tool {tool_number} was {outcome}",
        f"The damage charge you wrote on tool {tool_number} for {damage['cost']} was {outcome}. "
        + ("No more is needed." if outcome == "approved" else "You may rewrite it and send it for approval again."),
    )


def damage_reapproval_needed(shop_id: str, damage: dict, tool_number: str, who: str) -> None:
    staff_notice(
        shop_id, damage["created_by"], "damage_reapproval_needed", f"Damage charge on tool {tool_number} needs approval again",
        f"The cost or the photo of the damage charge you wrote on tool {tool_number} was changed by {who}, so the earlier "
        "approval no longer holds. A new manager approval is needed.",
    )
    managers_notice(
        shop_id, "damage_awaiting_approval", f"Damage charge on tool {tool_number} needs a new approval",
        f"The cost or the photo of a damage charge on tool {tool_number} was changed by {who}. Please sign in and approve, "
        "reject or withdraw the charge.",
    )


def shortfall_recorded(shop_id: str, booking: dict, customer_name: str, tool_number: str, amount: str) -> None:
    customer_notice(
        shop_id, booking["customer_id"], "shortfall_recorded", f"Shortfall owed on tool {tool_number}",
        f"Hello {customer_name}, the charges on your hire of tool {tool_number} came to more than the deposit. "
        f"The deposit was used up and {amount} stands recorded as owed by you. Please pay it at the counter.",
    )


def corrected_document(shop_id: str, booking: dict, customer_name: str, tool_number: str, what: str) -> None:
    customer_notice(
        shop_id, booking["customer_id"], "corrected_document", f"Corrected document for tool {tool_number}",
        f"Hello {customer_name}, a correction was made to your hire of tool {tool_number} ({what}). "
        "A corrected document was issued and the earlier version no longer counts.",
    )


def account_closed(shop_id: str, staff: dict) -> None:
    # the account is already closed when this is raised, so the notice reads the held address of the closed row
    staff_notice(
        shop_id, staff["user_id"], "account_closed", "Your HireDesk account was closed",
        f"Hello {staff['name']}, your HireDesk account was closed by the shop manager. The records you made keep your name.",
        include_closed=True,
    )
