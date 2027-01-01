"""Who is asking: the Bearer access token, the person, the active shop and the role they hold in it."""

from __future__ import annotations

from dataclasses import dataclass

from . import auth, rbac, store
from .errors import Forbidden, NotSignedIn


@dataclass
class Caller:
    user_id: str
    email: str
    name: str
    role: str
    shop_id: str
    shop_name: str
    staff_id: str
    is_installation_admin: bool
    token: str

    def may(self, permission: str) -> bool:
        return rbac.allowed(self.role, permission)

    def require(self, permission: str, why: str = "") -> None:
        if not self.may(permission):
            raise Forbidden(why or f"your role ({self.role}) may not do this")


def bearer(authorization: str | None) -> str:
    if not authorization or not isinstance(authorization, str):
        raise NotSignedIn("sign in first: this needs a Bearer access token")
    head, _, token = authorization.partition(" ")
    if head.lower() != "bearer" or not token.strip():
        raise NotSignedIn("sign in first: this needs a Bearer access token")
    return token.strip()


def _staff_rows(user_id: str) -> list[dict]:
    return store.get().read("staff", {"user_id": user_id}, order="id")


def caller_from_header(authorization: str | None) -> Caller:
    token = bearer(authorization)
    person = auth.who(token)
    rows = [row for row in _staff_rows(person["id"]) if row["state"] == "active"]
    if not rows:
        raise Forbidden("this account is closed, or belongs to no shop")
    chosen = next((row for row in rows if row.get("active")), rows[0])
    if not chosen.get("active"):
        store.get().update("staff", {"active": True}, {"staff_id": chosen["staff_id"]})
    shops = store.get().read("shops", {"shop_id": chosen["shop_id"]}, limit=1)
    shop_name = shops[0]["name"] if shops else ""
    return Caller(
        user_id=person["id"],
        email=person["email"],
        name=person.get("name") or chosen.get("name") or person["email"],
        role=chosen["role"],
        shop_id=chosen["shop_id"],
        shop_name=shop_name,
        staff_id=chosen["staff_id"],
        is_installation_admin=bool(chosen.get("is_installation_admin")),
        token=token,
    )


def caller_row(caller: Caller) -> dict:
    rows = store.get().read("staff", {"shop_id": caller.shop_id, "user_id": caller.user_id}, limit=1)
    return rows[0] if rows else {}
