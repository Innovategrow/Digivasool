"""
Tests for the second round of fixes: collectors linked by account (not name), expense/capital correction,
organisation deletion and restore, starting or joining another organisation while signed in, borrower logout,
the borrower login index, and the data tidy-up script.

Run:  cd backend && .venv/bin/python -m pytest tests/test_gaps_closed.py -q
Real Postgres (fresh database):  MT_TEST_DATABASE_URL=postgresql://.../some_test_db
"""
import pytest

from test_multitenant import LOAN, api, hdr, register, verify  # noqa: F401  (fixture + helpers)


def _staff(api, owner, name, phone, role="collector"):
    r = api.c.post("/api/staff/", headers=hdr(owner), json={"name": name, "role": role, "phone": phone})
    assert r.status_code == 200, r.text
    return r.json()


def _loan(api, owner, **over):
    r = api.c.post("/api/loans/", headers=hdr(owner), json={**LOAN, **over})
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ───────── collectors are accounts, not names ─────────

def test_a_namesake_never_inherits_someone_elses_borrowers_or_collections(api):
    owner = register(api, "+919500000001", "Ids Co")
    first = _staff(api, owner, "Col A", "+919510000001")
    loan = _loan(api, owner, customer_phone="9550000001", assigned_collectors=["Col A"])
    a = hdr(verify(api, "+919510000001"))
    pay = api.c.post(f"/api/loans/{loan['id']}/payments", headers=a, json={"amount": 100, "payment_method": "Cash"}).json()["payment"]
    # Col A is renamed; a NEW person then takes the old name
    assert api.c.patch(f"/api/staff/{first['id']}", headers=hdr(owner), json={"name": "Col A Old"}).status_code == 200
    _staff(api, owner, "Col A", "+919510000002")
    newcomer = hdr(verify(api, "+919510000002"))
    assert [l["id"] for l in api.c.get("/api/loans/", headers=newcomer).json()] == []
    assert api.c.post(f"/api/loans/{loan['id']}/payments", headers=newcomer, json={"amount": 1, "payment_method": "Cash"}).status_code == 403
    assert api.c.patch(f"/api/collector/payments/{pay['id']}", headers=newcomer, json={"amount": 5}).status_code == 403
    assert api.c.get("/api/collector/payments", headers=newcomer).json() == []
    # the renamed collector keeps everything
    renamed = hdr(verify(api, "+919510000001"))
    assert [l["id"] for l in api.c.get("/api/loans/", headers=renamed).json()] == [loan["id"]]
    assert [p["id"] for p in api.c.get("/api/collector/payments", headers=renamed).json()] == [pay["id"]]


def test_collector_account_ids_are_never_sent_to_the_app(api):
    owner = register(api, "+919500000002", "Private Ids Co")
    _staff(api, owner, "Col P", "+919510000003")
    loan = _loan(api, owner, customer_phone="9550000002", assigned_collectors=["Col P"])
    listed = api.c.get("/api/loans/", headers=hdr(owner)).json()
    assert all("assigned_collector_ids" not in l for l in listed)
    pay = api.c.post(f"/api/loans/{loan['id']}/payments", headers=hdr(owner), json={"amount": 10, "payment_method": "Cash"}).json()
    assert "collector_membership_id" not in pay["payment"]


# ───────── expenses and capital can be corrected ─────────

def test_expenses_and_capital_can_be_edited_deleted_and_are_not_saved_twice(api):
    owner = register(api, "+919500000003", "Books Co")
    h, key = hdr(owner), {**hdr(owner), "Idempotency-Key": "exp-1"}
    body = {"category": "Fuel", "amount": 300, "date": "2026-12-20", "description": "Bike"}
    first = api.c.post("/api/expenses/", headers=key, json=body).json()
    again = api.c.post("/api/expenses/", headers=key, json=body).json()
    assert first["id"] == again["id"] and len(api.c.get("/api/expenses/", headers=h).json()) == 1
    r = api.c.put(f"/api/expenses/{first['id']}", headers=h, json={**body, "amount": 350, "category": "Printing"})
    assert r.status_code == 200 and r.json()["amount"] == 350
    assert api.c.get("/api/expenses/", headers=h).json()[0]["category"] == "Printing"
    assert api.c.delete(f"/api/expenses/{first['id']}", headers=h).status_code == 200
    assert api.c.get("/api/expenses/", headers=h).json() == []
    assert api.c.delete(f"/api/expenses/{first['id']}", headers=h).status_code == 404
    cap = api.c.post("/api/capital/", headers={**h, "Idempotency-Key": "cap-1"}, json={"amount": 5000, "date": "2026-12-20"}).json()
    assert api.c.put(f"/api/capital/{cap['id']}", headers=h, json={"amount": 6000, "date": "2026-12-21"}).json()["amount"] == 6000
    assert api.c.delete(f"/api/capital/{cap['id']}", headers=h).status_code == 200
    assert api.c.get("/api/capital/", headers=h).json() == []


# ───────── organisations ─────────

def test_a_deleted_organisation_can_be_restored_by_an_operator(api, monkeypatch):
    owner = register(api, "+919500000004", "Oops Co")
    org_id = owner["organization"]["id"]
    assert api.c.post("/api/organizations/request-deletion", headers=hdr(owner), json={"confirm_name": "Oops Co"}).status_code == 200
    operator = verify(api, "+919000000001")
    assert api.c.post(f"/api/platform/organizations/{org_id}/restore", headers=hdr(operator), json={"reason": "owner mis-tap"}).status_code == 403
    monkeypatch.setenv("PLATFORM_ADMIN_PHONES", "9000000001")
    r = api.c.post(f"/api/platform/organizations/{org_id}/restore", headers=hdr(operator), json={"reason": "owner mis-tap"})
    assert r.status_code == 200 and r.json()["org_status"] == "active"
    assert verify(api, "+919500000004")["status"] == "ok"          # the owner can sign in again
    assert api.c.post(f"/api/platform/organizations/{org_id}/restore", headers=hdr(operator), json={"reason": "again"}).status_code == 400


def test_a_signed_in_person_can_start_or_join_another_organisation(api):
    owner = register(api, "+919500000005", "Lender One")
    _staff(api, owner, "Col J", "+919510000005")
    _loan(api, owner, customer_phone="9550000005", assigned_collectors=["Col J"])
    borrower = verify(api, "9550000005")                             # a borrower with exactly one membership
    assert borrower["status"] == "ok" and borrower["role"] == "borrower"
    r = api.c.post("/api/organizations/create-another", headers=hdr(borrower), json={"organization_name": "Borrower Biz"})
    assert r.status_code == 200 and r.json()["member_role"] == "OWNER" and r.json()["organization"]["name"] == "Borrower Biz"
    # a collector asks to join another organisation; it waits for that organisation's admins
    col = verify(api, "+919510000005")
    other = register(api, "+919500000006", "Lender Two")
    r = api.c.post("/api/organizations/join-another", headers=hdr(col),
                   json={"organization_code": other["organization"]["id"], "name": "Col J"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    pending = api.c.get("/api/organizations/join-requests", headers=hdr(other)).json()
    assert any(p["phone"] == "+919510000005" for p in pending)


def test_one_number_can_own_at_most_three_organisations(api):
    owner = register(api, "+919500000007", "Own 1")
    h = hdr(owner)
    for name in ("Own 2", "Own 3"):
        assert api.c.post("/api/organizations/create-another", headers=h, json={"organization_name": name}).status_code == 200
    r = api.c.post("/api/organizations/create-another", headers=h, json={"organization_name": "Own 4"})
    assert r.status_code == 400 and "most one number can own" in r.json()["detail"]


# ───────── borrowers ─────────

def test_borrower_logout_ends_the_session_on_the_server(api):
    owner = register(api, "+919500000008", "Logout Co")
    _staff(api, owner, "Col L", "+919510000008")
    _loan(api, owner, customer_phone="9550000008", assigned_collectors=["Col L"])
    b = hdr(verify(api, "9550000008"))
    assert api.c.get("/api/loans/by-customer", headers=b).status_code == 200
    assert api.c.post("/api/auth/logout", headers=b).status_code == 200
    api.identity.clear_cache()
    assert api.c.get("/api/loans/by-customer", headers=b).status_code == 401
    assert api.c.get("/api/loans/by-customer", headers=hdr(verify(api, "9550000008"))).status_code == 200   # signs in again


def test_borrower_login_uses_the_index_and_sees_new_lenders(api):
    one = register(api, "+919500000009", "Index One")
    _staff(api, one, "Col I", "+919510000009")
    _loan(api, one, customer_phone="9550000009", assigned_collectors=["Col I"])
    assert verify(api, "9550000009")["status"] == "ok"
    assert api.identity._borrower_index_doc("9550000009")["orgs"] == [one["organization"]["id"]]
    two = register(api, "+919500000010", "Index Two")
    _staff(api, two, "Col K", "+919510000010")
    _loan(api, two, customer_phone="9550000009", assigned_collectors=["Col K"])      # a second lender, after indexing
    both = verify(api, "9550000009")
    assert both["status"] == "select_org"
    assert {o["organization_id"] for o in both["organizations"]} == {one["organization"]["id"], two["organization"]["id"]}


# ───────── data tidy-up ─────────

def test_maintenance_moves_a_number_saved_with_a_leading_zero_so_it_can_sign_in(api):
    from scripts import maintenance
    owner = register(api, "+919500000011", "Legacy Phone Co")
    org_id = owner["organization"]["id"]
    old_id = f"{org_id}:09811122255"                                   # how an older version keyed "09811122255"
    with api.db.platform_scope():
        api.db.get_db_client().collection("memberships").document(old_id).set({
            "id": old_id, "org_id": org_id, "user_id": "u_09811122255", "phone": "09811122255", "phone_key": "09811122255",
            "name": "Legacy Col", "role": "COLLECTOR", "status": "active", "created_at": "2026-01-01", "sessions_revoked_before": 0})
    assert verify(api, "9811122255")["status"] == "register"           # can't sign in before the fix
    maintenance.fix_phones(apply=True)
    login = verify(api, "9811122255")
    assert login["status"] == "ok" and login["role"] == "collector" and login["name"] == "Legacy Col"
    assert api.identity.get_membership(old_id)["status"] == "inactive"
