"""Shops kept apart, roles by the role that decides over them, sign-in sessions and closing accounts."""

from __future__ import annotations

from conftest import OWNER, add_customer, add_staff, add_tool, bearer, bootstrap, login, signed_in


def test_two_shops_never_see_each_other(client):
    token, shop_a, owner_id = signed_in(client)
    customer = add_customer(client, token, name="Jamie Customer")
    tool = add_tool(client, token, number="HD-001")
    other = client.post("/api/shops", json={"name": "Second Shop"}, headers=bearer(token))
    assert other.status_code == 200
    shop_b = other.json()["shop_id"]
    # the new shop is the caller's active shop; switching back finds the first shop's records
    assert client.get(f"/api/customers/{customer['customer_id']}", headers=bearer(token)).status_code == 404
    back = client.post("/api/shops/select", json={"shop_id": shop_a}, headers=bearer(token))
    assert back.status_code == 200
    assert client.get(f"/api/customers/{customer['customer_id']}", headers=bearer(token)).status_code == 200
    # switch to the second shop: the first shop's records answer 404
    switched = client.post("/api/shops/select", json={"shop_id": shop_b}, headers=bearer(token))
    assert switched.status_code == 200
    assert client.get(f"/api/customers/{customer['customer_id']}", headers=bearer(token)).status_code == 404
    assert client.get(f"/api/tools/{tool['tool_id']}", headers=bearer(token)).status_code == 404
    assert client.get("/api/customers", headers=bearer(token)).json()["customers"] == []
    # another shop may use the same tool number
    assert add_tool(client, token, number="HD-001")["number"] == "HD-001"
    # a shop the caller does not belong to answers 404 on select
    assert client.post("/api/shops/select", json={"shop_id": "nobody-shop"}, headers=bearer(token)).status_code == 404


def test_staff_roles_and_last_manager_kept(client):
    token, shop_id, owner_id = signed_in(client)
    counter = add_staff(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    pair = login(client, "casey@example.com", "Casey-Counter-2027!")
    assert pair["role"] == "counter"
    # a counter staff member may not add staff or change roles
    denied = client.post("/api/staff", json={"name": "X", "email": "x@example.com", "password": "X-Password-2027!",
                                             "role": "manager"}, headers=bearer(pair["access_token"]))
    assert denied.status_code == 403
    # the manager alone demoting the last manager is refused
    staff = client.get("/api/staff", headers=bearer(token)).json()["staff"]
    mine = next(row for row in staff if row["user_id"] == owner_id)
    refuse = client.post(f"/api/staff/{mine['staff_id']}/role", json={"role": "counter"}, headers=bearer(token))
    assert refuse.status_code == 409
    assert "last manager" in refuse.json()["detail"]
    # a second manager may then be demoted by another manager
    second = add_staff(client, token, "Mona Manager", "mona@example.com", "Mona-Manager-2027!", "manager")
    changed = client.post(f"/api/staff/{second['user_id']}/role", json={"role": "workshop"}, headers=bearer(token))
    assert changed.status_code == 200 and changed.json()["role"] == "workshop"


def test_role_fixed_set_refuses_another_word(client):
    token, shop_id, owner_id = signed_in(client)
    r = client.post("/api/staff", json={"name": "Bad Role", "email": "bad@example.com",
                                        "password": "Bad-Role-2027!", "role": "owner"}, headers=bearer(token))
    assert r.status_code == 422 and r.json().get("field") == "role"


def test_closing_an_account_ends_their_sign_in_and_keeps_their_name(client):
    token, shop_id, owner_id = signed_in(client)
    counter = add_staff(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    ctoken = login(client, "casey@example.com", "Casey-Counter-2027!")["access_token"]
    customer = add_customer(client, ctoken, name="Jamie Customer")
    assert customer["customer_id"]
    # closing once by the manager
    closed = client.post(f"/api/staff/{counter['user_id']}/close", json={"reason": "Left the business"}, headers=bearer(token))
    assert closed.status_code == 200 and closed.json()["state"] == "closed"
    # their session is over, and a second close is refused
    assert client.get("/api/me", headers=bearer(ctoken)).status_code == 401
    assert client.post(f"/api/staff/{counter['user_id']}/close", json={"reason": "again"}, headers=bearer(token)).status_code == 409
    # the records they made keep their name
    from app import store
    row = store.get().read("customers", {"customer_id": customer["customer_id"]}, limit=1)[0]
    assert row["created_by"] == counter["user_id"]


def test_manager_cannot_close_their_own_account(client):
    token, shop_id, owner_id = signed_in(client)
    staff = client.get("/api/staff", headers=bearer(token)).json()["staff"]
    mine = next(row for row in staff if row["user_id"] == owner_id)
    r = client.post(f"/api/staff/{mine['staff_id']}/close", json={"reason": "me"}, headers=bearer(token))
    assert r.status_code == 409


def test_refresh_token_works_once_and_logout_ends_the_session(client):
    token, shop_id, owner_id = signed_in(client)
    pair = login(client, OWNER["email"], OWNER["password"])
    first = client.post("/api/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert first.status_code == 200 and first.json()["access_token"]
    replay = client.post("/api/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert replay.status_code == 401
    out = client.post("/api/auth/logout", headers=bearer(first.json()["access_token"]))
    assert out.status_code == 200 and out.json()["signed_out"] is True
    assert client.get("/api/me", headers=bearer(first.json()["access_token"])).status_code == 401


def test_password_reset_link_is_emailed_once_and_then_works(client):
    token, shop_id, owner_id = signed_in(client)
    import os
    os.environ["PLATFORM_BASE_URL"] = "http://hiredesk.test"
    forgot = client.post("/api/auth/forgot", json={"email": OWNER["email"]})
    assert forgot.status_code == 200
    assert "token" not in forgot.json()
    from app import store
    notices = store.get().read("notification_log", {"shop_id": shop_id}, order="-id")
    assert notices and "reset" in notices[0]["subject"].lower()
    assert "http://hiredesk.test/" in notices[0]["message"]
    token_text = notices[0]["message"].split("token=")[1].split(" ")[0]
    wrong = client.post("/api/auth/reset", json={"token": "made-up-reset-token", "new_password": "New-Password-2027!"})
    assert wrong.status_code in (400, 401)
    ok = client.post("/api/auth/reset", json={"token": token_text, "new_password": "New-Password-2027!"})
    assert ok.status_code == 200 and ok.json()["changed"] is True
    # the link works once
    again = client.post("/api/auth/reset", json={"token": token_text, "new_password": "Another-Password-2027!"})
    assert again.status_code in (400, 401)
    assert login(client, OWNER["email"], "New-Password-2027!")["role"] == "manager"


def test_installation_admin_may_name_the_manager_of_a_new_shop(client):
    token, shop_id, owner_id = signed_in(client)
    counter = add_staff(client, token, "Casey Counter", "casey@example.com", "Casey-Counter-2027!", "counter")
    named = client.post("/api/shops", json={"name": "Named Shop", "manager_email": "casey@example.com"}, headers=bearer(token))
    assert named.status_code == 200 and named.json()["manager_id"] == counter["user_id"]
    pair = login(client, "casey@example.com", "Casey-Counter-2027!")
    assert pair["role"] == "manager" and pair["shop_id"] == named.json()["shop_id"]
    # a manager who is not the installation administrator may not name another person
    other = client.post("/api/shops", json={"name": "Third"}, headers=bearer(pair["access_token"]))
    assert other.status_code == 200
    nested = client.post("/api/shops", json={"name": "Fourth", "manager_email": OWNER["email"]}, headers=bearer(pair["access_token"]))
    assert nested.status_code == 403
