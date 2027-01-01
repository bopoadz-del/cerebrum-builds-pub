"""The one page every user works from, and the health route that tells the truth about the store."""

from __future__ import annotations

import os

from conftest import OWNER, bootstrap, login, bearer, signed_in


def test_the_page_carries_every_control_and_a_phone_viewport(client):
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    html = page.text
    assert 'name="viewport"' in html and "width=device-width" in html
    for words in ["Sign in", "Open shop", "Add customer", "Replace ID photo", "Edit customer", "Remove customer",
                  "Add tool", "Edit price and deposit", "Remove tool", "Open repair", "Close repair", "Book tool",
                  "Take deposit", "Hand out", "Cancel booking", "Amend booking", "Return tool", "Waive late fee",
                  "Write damage", "Approve damage", "Reject damage", "Withdraw damage", "Revise damage", "Correct cost",
                  "Settle deposit", "Record shortfall", "Correct closed hire", "Correct condition",
                  "Issue corrected document", "Run monthly report", "Add staff", "Change role", "Close account",
                  "Send message", "Show audit", "Verify audit", "Ask", "Find free tools", "Sign out"]:
        assert words in html, words
    # the page is built from the reply fields the plan names
    for field in ["customer_id", "tool_id", "booking_id", "deposit_state", "late_fee_state", "shortfall_state",
                  "hand_out_condition", "return_condition", "waiver_reason", "damage_charge_id", "xlsx_file_id"]:
        assert field in html, field
    # responsive rules: nothing is wider than the screen on a phone
    assert "max-width:100%" in html.replace(" ", "") and "@media (max-width: 640px)" in html


def test_health_is_unhealthy_when_the_store_cannot_be_reached(client, tmp_path):
    os.environ["DATA_DIR"] = "/dev/null/not-a-folder"
    try:
        from app import store
        store.reset()
        r = client.get("/health")
        assert r.status_code == 503
        assert r.json()["status"] == "unhealthy" and r.json()["store"] is False
    finally:
        os.environ["DATA_DIR"] = str(tmp_path / "again")
        from app import store
        store.reset()
    assert client.get("/health").status_code == 200


def test_signing_out_clears_the_session(client):
    from conftest import signed_in as sign_in
    token, shop_id, owner_id = sign_in(client)
    assert client.get("/api/me", headers=bearer(token)).status_code == 200
    assert client.post("/api/auth/logout", headers=bearer(token)).status_code == 200
    assert client.get("/api/me", headers=bearer(token)).status_code == 401
    assert client.get("/api/customers", headers=bearer(token)).status_code == 401


def test_logout_all_ends_every_session(client):
    bootstrap(client)
    one = login(client, OWNER["email"], OWNER["password"])
    two = login(client, OWNER["email"], OWNER["password"])
    ended = client.post("/api/auth/logout-all", headers=bearer(one["access_token"]))
    assert ended.status_code == 200 and ended.json()["ended"] >= 1
    assert client.get("/api/me", headers=bearer(two["access_token"])).status_code == 401


def test_the_page_fetches_every_file_with_the_sign_in_and_says_money_is_recorded_not_moved(client):
    html = client.get("/").text
    # a plain link to a signed-in route opens a 401: the page sends the sign-in with every file and document
    assert 'href="/api/files/' not in html and 'href="/api/documents/' not in html
    assert 'data-file=' in html and "'/api/files/'" in html and "'/api/documents/'" in html
    # plain words at the place the person acts: money is recorded, not moved
    assert "Money is recorded, not moved" in html
    assert "deposit" in html.lower()


def test_take_deposit_is_not_offered_on_a_hire_whose_deposit_is_already_held(client):
    html = client.get("/").text
    guard = html.index("b.deposit_state === 'pending'")
    button = html.index('data-act="deposit"')
    # the Take deposit control stands inside the guard for a deposit still pending, so it is gone once held
    assert guard < button
    assert html.index('data-act="handout"') > html.index("b.deposit_state === 'held'")
