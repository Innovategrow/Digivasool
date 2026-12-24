"""
Regression tests for the full-app review (December 2026): money integrity, input validation, staff identity,
private uploads and borrower privacy.

Run:  cd backend && .venv/bin/python -m pytest tests/test_integrity_fixes.py -q
Real Postgres (fresh database):  MT_TEST_DATABASE_URL=postgresql://.../some_test_db  (same switch as test_multitenant)
"""
import io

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


def _pay(api, headers, loan_id, amount, **extra):
    return api.c.post(f"/api/loans/{loan_id}/payments", headers=headers,
                      json={"amount": amount, "payment_method": "Cash", **extra})


def _listed(api, owner, loan_id):
    return next(l for l in api.c.get("/api/loans/", headers=hdr(owner)).json() if l["id"] == loan_id)


# ───────── payments ─────────

def test_overpayment_and_paying_a_closed_loan_are_refused(api):
    owner = register(api, "+919400000001", "Pay Co")
    _staff(api, owner, "Col X", "+919410000011")
    loan = _loan(api, owner, loan_amount=1000, customer_phone="9440000001")
    r = _pay(api, hdr(owner), loan["id"], 1500)
    assert r.status_code == 400 and "more than" in r.json()["detail"]
    r = _pay(api, hdr(owner), loan["id"], 1000)
    assert r.status_code == 200 and r.json()["data"]["status"] == "closed"
    r = _pay(api, hdr(owner), loan["id"], 0)
    assert r.status_code == 400 and "fully paid" in r.json()["detail"]


def test_payments_in_paise_close_the_loan_exactly(api):
    owner = register(api, "+919400000002", "Paise Co")
    _staff(api, owner, "Col X", "+919410000012")
    loan = _loan(api, owner, loan_amount=500, customer_phone="9440000002")
    for amount in (140.94, 83.38, 52.51, 101.85, 121.32):           # adds up to exactly 500.00
        assert _pay(api, hdr(owner), loan["id"], amount).status_code == 200
    listed = _listed(api, owner, loan["id"])
    assert listed["pending_amount"] == 0 and listed["status"] == "closed"


def test_late_fee_never_reduces_the_balance(api):
    owner = register(api, "+919400000003", "Fee Co")
    _staff(api, owner, "Col X", "+919410000013")
    loan = _loan(api, owner, loan_amount=10000, customer_phone="9440000003")
    r = _pay(api, hdr(owner), loan["id"], 250, penalty_amount=50)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["pending_amount"] == 9750 and r.json()["data"]["penalty_collected"] == 50
    assert r.json()["payment"]["penalty_amount"] == 50
    d = api.c.delete(f"/api/collector/payments/{r.json()['payment']['id']}", headers=hdr(owner))
    assert d.status_code == 200 and d.json()["loan"]["pending_amount"] == 10000 and d.json()["loan"]["penalty_collected"] == 0


def test_editing_a_payment_without_a_method_keeps_the_method(api):
    owner = register(api, "+919400000004", "Edit Co")
    _staff(api, owner, "Col X", "+919410000014")
    loan = _loan(api, owner, customer_phone="9440000004")
    pay = _pay(api, hdr(owner), loan["id"], 300, payment_method="GPay").json()["payment"]
    r = api.c.patch(f"/api/collector/payments/{pay['id']}", headers=hdr(owner), json={"amount": 400})
    assert r.status_code == 200 and r.json()["data"]["payment_method"] == "GPay"
    assert r.json()["loan"]["pending_amount"] == 9600


def test_payment_changes_on_a_deleted_borrower_are_refused_and_stats_skip_it(api):
    owner = register(api, "+919400000005", "Bin Co")
    _staff(api, owner, "Col X", "+919410000015")
    col = hdr(verify(api, "+919410000015"))
    loan = _loan(api, owner, customer_phone="9440000005")
    pay = _pay(api, col, loan["id"], 300).json()["payment"]
    before = api.c.get("/api/loans/stats", headers=hdr(owner)).json()
    assert api.c.delete(f"/api/loans/{loan['id']}", headers=hdr(owner)).status_code == 200
    assert api.c.patch(f"/api/collector/payments/{pay['id']}", headers=col, json={"amount": 100}).status_code == 409
    assert api.c.delete(f"/api/collector/payments/{pay['id']}", headers=col).status_code == 409
    after = api.c.get("/api/loans/stats", headers=hdr(owner)).json()
    assert after["total_due"] == before["total_due"] - 10000 and after["total_collected"] == before["total_collected"] - 300
    # still restorable, with its payment intact
    assert api.c.post(f"/api/loans/{loan['id']}/restore", headers=hdr(owner)).status_code == 200
    assert _listed(api, owner, loan["id"])["collected_amount"] == 300


def test_a_failure_part_way_through_a_payment_saves_nothing(api, monkeypatch):
    owner = register(api, "+919400000006", "Atomic Co")
    _staff(api, owner, "Col X", "+919410000016")
    loan = _loan(api, owner, customer_phone="9440000006")
    key = {**hdr(owner), "Idempotency-Key": "pay-once-123"}

    def boom(*a, **k):
        raise RuntimeError("database went away")
    monkeypatch.setattr(api.main, "_write_audit", boom)       # fails after the payment row and loan update
    with pytest.raises(RuntimeError):
        _pay(api, key, loan["id"], 500)
    monkeypatch.undo()
    assert api.c.get(f"/api/loans/{loan['id']}/payments", headers=hdr(owner)).json() == []
    assert _listed(api, owner, loan["id"])["collected_amount"] == 0
    # the retry (same key) records it exactly once, and a second retry returns the same result
    first = _pay(api, key, loan["id"], 500)
    again = _pay(api, key, loan["id"], 500)
    assert first.status_code == again.status_code == 200 and first.json()["payment"]["id"] == again.json()["payment"]["id"]
    assert len(api.c.get(f"/api/loans/{loan['id']}/payments", headers=hdr(owner)).json()) == 1
    assert _listed(api, owner, loan["id"])["collected_amount"] == 500


def test_merging_a_closed_loan_with_an_active_one_keeps_the_balance_visible(api):
    owner = register(api, "+919400000007", "Merge Co")
    _staff(api, owner, "Col X", "+919410000017")
    _staff(api, owner, "Col Y", "+919410000027")
    paid = _loan(api, owner, loan_amount=1000, customer_phone="9440000007")
    owing = _loan(api, owner, loan_amount=4000, customer_phone="9440000008", assigned_collectors=["Col Y"])
    assert _pay(api, hdr(owner), paid["id"], 1000).json()["data"]["status"] == "closed"
    assert _pay(api, hdr(owner), owing["id"], 0).status_code == 200           # one "not paid" day
    r = api.c.post("/api/loans/merge", headers=hdr(owner),
                   json={"primary_loan_id": paid["id"], "secondary_loan_id": owing["id"]})
    assert r.status_code == 200, r.text
    merged = _listed(api, owner, paid["id"])
    assert merged["status"] == "active" and merged["pending_amount"] == 4000
    assert set(merged["assigned_collectors"]) == {"Col X", "Col Y"}
    assert merged["total_days_paid"] == 1 and merged["total_days_not_paid"] == 1


# ───────── input validation ─────────

def test_bad_dates_are_rejected_before_anything_is_saved(api):
    owner = register(api, "+919400000009", "Date Co")
    _staff(api, owner, "Col X", "+919410000019")
    count = len(api.c.get("/api/loans/", headers=hdr(owner)).json())
    key = {**hdr(owner), "Idempotency-Key": "bad-date-1"}
    for _ in range(2):
        r = api.c.post("/api/loans/", headers=key, json={**LOAN, "closing_date": "01/12/2026"})
        assert r.status_code == 422 and "date" in r.json()["detail"].lower()
    assert len(api.c.get("/api/loans/", headers=hdr(owner)).json()) == count
    ok = _loan(api, owner, closing_date="2026-12-01T00:00:00.000Z", customer_phone="9440000009")
    assert ok["closing_date"] == "2026-12-01"
    assert api.c.post("/api/expenses/", headers=hdr(owner), json={"category": "Fuel", "amount": 10, "date": ""}).status_code == 422
    assert _pay(api, hdr(owner), ok["id"], 10, payment_date="yesterday").status_code == 422


def test_negative_charges_and_instalments_are_rejected(api):
    owner = register(api, "+919400000010", "Neg Co")
    _staff(api, owner, "Col X", "+919410000020")
    for field in ("monthly_interest_amount", "field_visit_charge", "repayment_amount"):
        r = api.c.post("/api/loans/", headers=hdr(owner), json={**LOAN, field: -100})
        assert r.status_code == 422, field


def test_account_numbers_continue_past_999(api):
    owner = register(api, "+919400000021", "Big Book Co")
    _staff(api, owner, "Col X", "+919410000031")
    with api.db.as_org(owner["organization"]["id"]):
        loans = api.db.get_db_client().collection("loans")
        for n in range(1000):
            loans.document(f"fill-{n}").set({"account_number": f"{n:03d}", "status": "deleted", "is_deleted": True})
    loan = _loan(api, owner, customer_phone="9440000021")
    assert len(loan["account_number"]) == 4


# ───────── staff identity ─────────

def test_a_number_saved_with_a_leading_zero_can_sign_in(api):
    owner = register(api, "+919400000022", "Zero Co")
    _staff(api, owner, "Zero Collector", "09811122233")
    login = verify(api, "9811122233")
    assert login["status"] == "ok" and login["role"] == "collector"


def test_two_team_members_cannot_share_a_name(api):
    owner = register(api, "+919400000023", "Name Co")
    _staff(api, owner, "Ravi", "+919410000033")
    r = api.c.post("/api/staff/", headers=hdr(owner), json={"name": " ravi ", "role": "collector", "phone": "+919400000034"})
    assert r.status_code == 400 and "already has this name" in r.json()["detail"]


def test_a_renamed_collector_keeps_their_history_and_signs_in_again(api):
    owner = register(api, "+919400000024", "Rename Co")
    staff = _staff(api, owner, "Col R", "+919410000035")
    loan = _loan(api, owner, customer_phone="9440000024", assigned_collectors=["Col R"])
    old = hdr(verify(api, "+919410000035"))
    pay = _pay(api, old, loan["id"], 200).json()["payment"]
    r = api.c.patch(f"/api/staff/{staff['id']}", headers=hdr(owner), json={"name": "Col R2"})
    assert r.status_code == 200, r.text
    api.identity.clear_cache()
    assert api.c.get("/api/collector/payments", headers=old).status_code == 401      # old name in that session
    new = hdr(verify(api, "+919410000035"))
    assert [p["id"] for p in api.c.get("/api/collector/payments", headers=new).json()] == [pay["id"]]
    assert api.c.patch(f"/api/collector/payments/{pay['id']}", headers=new, json={"amount": 250}).status_code == 200
    assert _listed(api, owner, loan["id"])["assigned_collectors"] == ["Col R2"]


def test_leaving_an_organisation_protects_borrowers_and_ends_sessions(api):
    owner = register(api, "+919400000025", "Leave Co")
    _staff(api, owner, "Col L", "+919410000036")
    _staff(api, owner, "Col M", "+919410000037")
    loan = _loan(api, owner, customer_phone="9440000025", assigned_collectors=["Col L"])
    col = hdr(verify(api, "+919410000036"))
    r = api.c.post("/api/account/delete", headers=col)
    assert r.status_code == 400 and "Reassign" in r.json()["detail"]
    api.c.patch(f"/api/loans/{loan['id']}", headers=hdr(owner), json={"assigned_collectors": ["Col L", "Col M"]})
    assert api.c.post("/api/account/delete", headers=col).status_code == 200
    api.identity.clear_cache()
    assert api.c.get("/api/collector/payments", headers=col).status_code == 401
    assert _listed(api, owner, loan["id"])["assigned_collectors"] == ["Col M"]


def test_the_old_admin_access_request_endpoints_are_gone(api):
    # Approving one silently created an ADMIN on the next restart; staff now join through approved join requests.
    owner = hdr(verify(api, "+919000000001"))
    assert api.c.get("/api/admin/access-requests", headers=owner).status_code in (404, 405)
    assert api.c.post("/api/admin/access-requests/any/approve", headers=owner).status_code in (404, 405)


# ───────── uploads, SMS, borrower privacy ─────────

def test_uploads_need_a_live_staff_session_and_never_leave_the_organisation(api):
    owner = register(api, "+919400000026", "Files Co")
    _staff(api, owner, "Col F", "+919410000038")
    _loan(api, owner, customer_phone="9440000026", assigned_collectors=["Col F"])
    leaver = _staff(api, owner, "Col G", "+919410000039")
    col = hdr(verify(api, "+919410000039"))
    up = api.c.post("/api/loans/upload-proof?loan_id=L1", headers=col,
                    files={"file": ("proof.png", io.BytesIO(b"\x89PNG proof"), "image/png")})
    assert up.status_code == 200, up.text
    # The API hands out short-lived signed links (for <img src>); the session checks apply to the plain path
    url = up.json()["file_path"].split("?")[0]
    assert api.c.get(url, headers=col).status_code == 200
    borrower = hdr(verify(api, "9440000026"))
    assert api.c.get(url, headers=borrower).status_code == 403
    org = owner["organization"]["id"]
    assert api.c.get(f"/uploads/{org}/%2e%2e/ORG_001/x.png", headers=col).status_code == 404
    assert api.c.delete(f"/api/staff/{leaver['id']}", headers=hdr(owner)).status_code == 200
    api.identity.clear_cache()
    assert api.c.get(url, headers=col).status_code == 401


def test_borrower_verification_codes_are_limited(api):
    owner = register(api, "+919400000027", "Sms Co")
    api.otp._hits.clear()
    assert api.c.post("/api/auth/borrower/send-otp", headers=hdr(owner), json={"phone": "12"}).status_code == 400
    codes = [api.c.post("/api/auth/borrower/send-otp", headers=hdr(owner), json={"phone": "9440000027"}).status_code
             for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_the_alternate_number_follows_the_loan_without_seeing_kyc(api):
    owner = register(api, "+919400000028", "Kyc Co")
    _staff(api, owner, "Col K", "+919410000040")
    _loan(api, owner, customer_phone="9440000028", alternate_phone="9440000029", aadhaar_number="123412341234",
          guarantor_name="Guarantor G", assigned_collectors=["Col K"])
    alt = api.c.get("/api/loans/by-customer", headers=hdr(verify(api, "9440000029"))).json()
    assert alt[0]["aadhaar_number"] == "" and alt[0]["guarantor_name"] == "" and alt[0]["book"] == "finance"
    own = api.c.get("/api/loans/by-customer", headers=hdr(verify(api, "9440000028"))).json()
    assert own[0]["aadhaar_number"] == "123412341234" and own[0]["guarantor_name"] == "Guarantor G"


def test_whatsapp_links_carry_the_country_code(api):
    owner = register(api, "+919400000030", "Wa Co")
    _staff(api, owner, "Col W", "+919410000041")
    loan = _loan(api, owner, customer_phone="9440000030", assigned_collectors=["Col W"])
    r = _pay(api, hdr(owner), loan["id"], 100)
    assert r.json()["whatsapp"]["notify_borrower_url"].startswith("https://wa.me/919440000030?")
    assert all(a["url"].startswith("https://wa.me/91") for a in r.json()["whatsapp"]["notify_admin_urls"])


def test_borrowers_pay_the_upi_id_their_own_lender_set(api):
    owner = register(api, "+919400000031", "Upi Co")
    _staff(api, owner, "Col U", "+919410000042")
    _loan(api, owner, customer_phone="9440000031", assigned_collectors=["Col U"])
    h = hdr(owner)
    assert api.c.put("/api/organizations/payment-settings", headers=h, json={"upi_id": "not a upi"}).status_code == 422
    r = api.c.put("/api/organizations/payment-settings", headers=h,
                  json={"upi_id": "lender@okaxis", "payee_name": "Upi Co", "contact_phone": "9440000077"})
    assert r.status_code == 200 and r.json()["upi_id"] == "lender@okaxis"
    borrower = hdr(verify(api, "9440000031"))
    settings = api.c.get("/api/organizations/current", headers=borrower).json()["payment_settings"]
    assert settings == {"upi_id": "lender@okaxis", "payee_name": "Upi Co", "contact_phone": "9440000077"}
    col = hdr(verify(api, "+919410000042"))
    assert api.c.put("/api/organizations/payment-settings", headers=col, json={"upi_id": "x@y"}).status_code == 403
    # another organisation's borrowers never see it
    other = register(api, "+919400000032", "Other Upi Co")
    _staff(api, other, "Col V", "+919410000043")
    _loan(api, other, customer_phone="9440000032", assigned_collectors=["Col V"])
    theirs = api.c.get("/api/organizations/current", headers=hdr(verify(api, "9440000032"))).json()["payment_settings"]
    assert theirs["upi_id"] == ""


def test_excel_export_survives_control_characters_and_never_contains_formulas(api):
    from openpyxl import load_workbook
    owner = register(api, "+919400000033", "Excel Co")
    _staff(api, owner, "Col E", "+919410000044")
    loan = _loan(api, owner, customer_phone="9440000033", customer_name="=HYPERLINK(1)", assigned_collectors=["Col E"])
    assert _pay(api, hdr(owner), loan["id"], 100, notes="pasted\x0bnote").status_code == 200
    r = api.c.get("/api/reports/export.xlsx", headers=hdr(owner))
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    assert not [c.coordinate for ws in wb for row in ws.iter_rows() for c in row if c.data_type == "f"]


def test_a_grandfathered_organisation_is_not_sold_a_plan_that_would_end(api):
    owner = verify(api, "+919000000001")                   # owner of the legacy organisation
    state = api.c.get("/api/subscriptions/current", headers=hdr(owner)).json()["state"]
    if state != "grandfathered":
        pytest.skip(f"legacy organisation is {state} in this environment")
    r = api.c.post("/api/subscriptions/create-order", headers=hdr(owner), json={"plan_type": "monthly"})
    assert r.status_code == 400 and "no end date" in r.json()["detail"]


# ───────── India dates and SMS wording (no API needed) ─────────

def test_business_dates_follow_india_time(api):
    assert api.db.ist_date("2026-12-23T20:30:00Z") == "2026-12-24"        # 02:00 IST on the 24th
    assert api.db.ist_date("2026-12-24T03:00:00+00:00") == "2026-12-24"
    assert api.db.ist_date("2026-12-24") == "2026-12-24"
    assert api.db.ist_date("2026-12-24T10:00:00") == "2026-12-24"
    assert api.db.ist_date("garbage") == ""


def test_disbursement_sms_states_the_instalment_and_the_full_amount():
    from services.sms import build_disbursement_sms
    text = build_disbursement_sms(language="en", name="Kavya", account_number="151", loan_amount=10000,
                                  cash_disbursed=8200, installment=200, due_date="2027-03-24", frequency="daily",
                                  total_due=10000)
    assert "Rs.200 per day" in text and "full amount Rs.10,000 by 2027-03-24" in text
