"""The same store on real PostgreSQL, as deployed (Azure Database for PostgreSQL). Skipped unless
MONIVAHTI_TEST_DATABASE_URL points at a disposable database; CI runs a PostgreSQL service.

    MONIVAHTI_TEST_DATABASE_URL=postgresql://postgres@localhost:5432/monivahti_test pytest
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from monivahti.api import create_app
from monivahti.config import parse_watch_text
from monivahti.runner import run_watch
from monivahti.store import Base, connect, database_url
from tests.fakes import FakeHttp

URL = os.environ.get("MONIVAHTI_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="MONIVAHTI_TEST_DATABASE_URL not set")

WATCH = """name = "cheap"
source = { type = "http_json", url = "https://example.test/price" }
extract = { type = "fields", each = "data", fields = { hour = "hour", price = "price" } }
condition = { type = "compare", field = "price", op = "<", value = 3 }
"""
PRICES = {"data": [{"hour": "08:00", "price": 2.5}, {"hour": "Ä 10:00", "price": 1.9}]}


@pytest.fixture
def sessions():
    factory = connect(URL)
    Base.metadata.drop_all(factory.kw["bind"])  # start clean: this database is disposable
    return connect(URL)


def test_plain_postgresql_urls_use_psycopg_3():
    assert database_url("postgresql://u:p@h/db?sslmode=require") == (
        "postgresql+psycopg://u:p@h/db?sslmode=require"
    )
    assert database_url("postgres://u@h/db").startswith("postgresql+psycopg://")
    assert database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_runs_events_and_dedup_on_postgres(sessions):
    watch = parse_watch_text(WATCH)
    with sessions() as session:
        first = run_watch(watch, session, FakeHttp(PRICES))
        changed = {"data": PRICES["data"] + [{"hour": "12:00", "price": 9}]}
        second = run_watch(watch, session, FakeHttp(changed))
        version = session.execute(text("select version()")).scalar()
    assert version.startswith("PostgreSQL")
    assert [o.status for o in first] == ["new", "new"]
    assert [o.status for o in second] == ["seen", "seen", "no_match"]


def test_dashboard_api_on_postgres(sessions):
    api = TestClient(create_app(sessions, FakeHttp(PRICES), static_dir=None))
    assert api.post("/api/watches", json={"toml": WATCH}).status_code == 200
    assert api.post("/api/watches", json={"toml": WATCH}).status_code == 409  # unique name
    assert api.post("/api/try", json={"toml": WATCH}).json()["records"][1]["hour"] == "Ä 10:00"
    (listed,) = api.get("/api/watches").json()
    assert listed["name"] == "cheap" and listed["updated_at"].endswith("+00:00")
