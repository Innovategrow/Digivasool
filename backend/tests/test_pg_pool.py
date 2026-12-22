"""
PostgresStore's connection pool, against a real Postgres.

    RLS_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/rls_test .venv/bin/python -m pytest tests/test_pg_pool.py -q

Skipped unless RLS_TEST_DATABASE_URL is set; refuses any database whose name does not contain "test".
"""
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
URL = os.environ.get("RLS_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="set RLS_TEST_DATABASE_URL to run the Postgres pool tests")

psycopg = pytest.importorskip("psycopg")


@pytest.fixture(scope="module")
def store():
    admin = psycopg.connect(URL, autocommit=True)
    assert "test" in admin.execute("select current_database()").fetchone()[0]
    admin.execute("DROP TABLE IF EXISTS documents, files, schema_migrations CASCADE")
    admin.close()
    import db
    s = db.PostgresStore(URL, pool_size=4)
    yield s
    for c in s._idle:
        c.close()


def test_requests_run_side_by_side(store):
    """Four 1-second queries finish in about 1s, not 4s: they no longer queue on one connection."""
    errors = []

    def slow():
        try:
            store._run("ORG_A", "SELECT pg_sleep(1)", fetch="one")
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    threads = [threading.Thread(target=slow) for _ in range(4)]
    t0 = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert time.monotonic() - t0 < 2.5


def test_reconnects_after_the_server_drops_connections(store):
    store._run("ORG_A", "SELECT 1", fetch="one")
    admin = psycopg.connect(URL, autocommit=True)
    admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                  "WHERE datname = current_database() AND pid <> pg_backend_pid()")
    admin.close()
    time.sleep(0.2)
    for _ in range(store.pool_size + 1):  # every idle connection is dead; each call must still work
        assert store._run("ORG_A", "SELECT 1", fetch="one") == (1,)


def test_failed_statements_do_not_leak_pool_slots(store):
    for _ in range(store.pool_size * 2):
        with pytest.raises(psycopg.Error):
            store._run("ORG_A", "SELECT * FROM no_such_table", fetch="all")
    assert store._run("ORG_A", "SELECT 1", fetch="one") == (1,)


def test_organisations_stay_isolated_on_reused_connections(store):
    store._write("ORG_A", "loans", "a1", {"owner": "A"})
    store._write("ORG_B", "loans", "b1", {"owner": "B"})

    seen = {}

    def scan(org):
        for _ in range(20):
            ids = {doc_id for doc_id, _ in store._scan(org, "loans")}
            seen.setdefault(org, set()).update(ids)

    threads = [threading.Thread(target=scan, args=(org,)) for org in ("ORG_A", "ORG_B") * 3]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {"ORG_A": {"a1"}, "ORG_B": {"b1"}}


def test_ping(store):
    assert store.ping() is True
