"""
The main money flows through the real API on REAL Postgres (production uses Postgres; the rest of the
suite uses SQLite, which is how a Postgres-only crash in document updates once reached production).

    createdb api_test
    RLS_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/api_test .venv/bin/python -m pytest tests/test_api_postgres.py -q

Skipped unless RLS_TEST_DATABASE_URL is set. It refuses any database whose name does not contain "test"
(it drops and recreates the tables). The flow runs in a child process so its environment and module
reloads can never leak into the SQLite tests that share this pytest run.
"""
import os
import subprocess
import sys
import tempfile

import pytest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = os.environ.get("RLS_TEST_DATABASE_URL", "")


@pytest.mark.skipif(not URL, reason="set RLS_TEST_DATABASE_URL to run the Postgres API tests")
def test_money_flows_on_postgres():
    tmp = tempfile.mkdtemp()
    env = {**os.environ,
           "DB_BACKEND": "postgres", "DATABASE_URL": URL, "UPLOAD_DIR": os.path.join(tmp, "uploads"),
           "SEED_DEMO_DATA": "false", "OTP_DEV_MODE": "true", "AUTH_SECRET": "pg-test-secret-0123456789abcdef",
           "ADMIN_USERS": "PG Admin:+919000000001", "COLLECTOR_USERS": "Collector 1:+919000000002",
           "LEGACY_OWNER_PHONE": "", "SUBSCRIPTION_EXEMPT_PHONES": "", "FAST2SMS_API_KEY": "",
           "GOOGLE_SHEET_ID": "", "OTP_SCREEN_PHONES": "", "FRONTEND_DIST": os.path.join(tmp, "no-dist")}
    run = subprocess.run([sys.executable, os.path.abspath(__file__), "--flow"], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, f"flow failed:\n{run.stdout[-4000:]}\n{run.stderr[-4000:]}"
    assert "FLOW OK" in run.stdout


def _reset_database(url: str):
    import psycopg
    with psycopg.connect(url, autocommit=True) as c:
        name = c.execute("select current_database()").fetchone()[0]
        assert "test" in name, f"refusing to reset database {name!r}: its name must contain 'test'"
        c.execute("DROP TABLE IF EXISTS documents, files, schema_migrations CASCADE")


def _flow():  # runs in the child process
    sys.path.insert(0, BACKEND)
    _reset_database(os.environ["DATABASE_URL"])
    from fastapi.testclient import TestClient
    import main

    with TestClient(main.app) as client:
        assert client.get("/api/health").json()["storage"] == "postgres"

        def login(phone, role):
            otp = client.post("/api/auth/request-otp", json={"contact": phone}).json()["dev_otp"]
            r = client.post("/api/auth/verify-otp", json={"contact": phone, "otp": otp})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['token']}"}

        admin = login("+919000000001", "admin")
        collector = login("+919000000002", "collector")

        loan_body = {
            "customer_id": "CUST-PG1", "customer_name": "Postgres Borrower", "customer_phone": "9876500011",
            "zone": "Peelamedu", "loan_amount": 10000, "terms_accepted": True, "monthly_interest_amount": 1800,
            "start_date": "2026-09-01", "closing_date": "2026-12-01", "repayment_frequency": "daily",
            "repayment_amount": 250, "assigned_collectors": ["Collector 1"],
        }
        r = client.post("/api/loans/", json=loan_body, headers=admin)
        assert r.status_code == 200, r.text
        loan_id = r.json()["data"]["id"]

        # The borrower list (it backfills account numbers with a document update)
        assert client.get("/api/loans/", headers=admin).status_code == 200

        # Record a payment: the loan totals must change and the request must succeed
        r = client.post(f"/api/loans/{loan_id}/payments", headers=collector,
                        json={"amount": 2500, "payment_method": "Cash"})
        assert r.status_code == 200, r.text
        payment_id = r.json()["payment"]["id"]
        loan = next(l for l in client.get("/api/loans/", headers=admin).json() if l["id"] == loan_id)
        assert loan["collected_amount"] == 2500 and loan["pending_amount"] == 7500, loan

        # Edit, then delete, that payment
        r = client.patch(f"/api/collector/payments/{payment_id}", headers=collector,
                         json={"amount": 3000, "payment_method": "GPay"})
        assert r.status_code == 200, r.text
        assert r.json()["loan"]["pending_amount"] == 7000
        r = client.delete(f"/api/collector/payments/{payment_id}", headers=collector)
        assert r.status_code == 200, r.text
        assert r.json()["loan"]["pending_amount"] == 10000

        # Edit the borrower, pay in full, close
        r = client.patch(f"/api/loans/{loan_id}", headers=admin, json={"shop_name": "PG Stores"})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/loans/{loan_id}/payments", headers=admin, json={"amount": 10000, "payment_method": "Cash"})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == "closed"

        # Soft delete and restore
        assert client.delete(f"/api/loans/{loan_id}", headers=admin).status_code == 200
        assert client.post(f"/api/loans/{loan_id}/restore", headers=admin).status_code == 200

        # Staff edit (membership update) and logout (session revocation)
        staff = client.get("/api/staff/", headers=admin).json()
        col = next(s for s in staff if s["name"] == "Collector 1")
        r = client.patch(f"/api/staff/{col['id']}", headers=admin, json={"target": 5000})
        assert r.status_code == 200, r.text
        assert client.post("/api/auth/logout", headers=collector).status_code == 200
        assert client.get("/api/loans/", headers=collector).status_code == 401

    print("FLOW OK")


if __name__ == "__main__" and "--flow" in sys.argv:
    _flow()
