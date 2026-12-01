"""The dashboard API, through FastAPI's test client: real routes and database, fake HTTP."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from monivahti.api import create_app
from monivahti.cli import main
from monivahti.store import Event, Run, connect, event_key
from tests.fakes import FakeHttp

WATCH = """name = "cheap"
source = { type = "http_json", url = "https://example.test/price" }
extract = { type = "fields", each = "data", fields = { hour = "hour", price = "price" } }
condition = { type = "compare", field = "price", op = "<", value = 3 }
"""
PRICES = {"data": [{"hour": 1, "price": 2.5}, {"hour": 2, "price": 7.0}]}


@pytest.fixture
def sessions():
    return connect("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})


def client(sessions, *bodies, token=None):
    return TestClient(create_app(sessions, FakeHttp(*bodies), token=token, static_dir=None))


def test_try_shows_every_stage(sessions):
    result = client(sessions, PRICES).post("/api/try", json={"toml": WATCH}).json()
    assert result["status"] == "ok"
    assert '"price": 2.5' in result["source"]
    assert result["records"] == [{"hour": 1, "price": 2.5}, {"hour": 2, "price": 7.0}]
    assert [(c["matched"], c["seen"]) for c in result["checks"]] == [(True, False), (False, None)]


def test_try_says_which_records_are_already_events(sessions):
    with sessions() as s:
        s.add(Event(watch="cheap", key=event_key("cheap", {"hour": 1, "price": 2.5}),
                    record={}, reason="", created_at=datetime.now(UTC)))  # fmt: skip
        s.commit()
    result = client(sessions, PRICES).post("/api/try", json={"toml": WATCH}).json()
    assert result["checks"][0]["seen"] is True


def test_try_says_where_it_stopped(sessions):
    broken = WATCH.replace('price = "price"', 'price = "cost"')
    result = client(sessions, PRICES).post("/api/try", json={"toml": broken}).json()
    assert result["status"] == "error" and result["stage"] == "extract"
    assert "cost" in result["error"]
    assert result["source"]  # what the source returned is still shown, to help fix the path


def test_bad_toml_is_a_400_with_the_reason(sessions):
    response = client(sessions).post("/api/try", json={"toml": 'name = "x'})
    assert response.status_code == 400
    assert "not valid TOML" in response.json()["detail"]
    response = client(sessions).post("/api/try", json={"toml": 'name = "x"'})
    assert response.json()["detail"] == "x: source needs a table with a type"


def test_save_list_and_delete(sessions):
    api = client(sessions)
    assert api.post("/api/watches", json={"toml": WATCH}).status_code == 200
    with sessions() as s:
        s.add(Run(watch="cheap", started_at=datetime(2026, 12, 1, 12), status="new", detail="d"))
        s.commit()
    (listed,) = api.get("/api/watches").json()
    assert listed["name"] == "cheap" and listed["toml"] == WATCH and listed["events"] == 0
    # stored without a zone by SQLite, sent with one so the browser shows the right local time
    assert listed["last_run"]["started_at"] == "2026-12-01T12:00:00+00:00"
    assert api.delete("/api/watches/cheap").status_code == 204
    assert api.get("/api/watches").json() == []
    assert api.get("/api/watches/cheap").status_code == 404


def test_saving_never_overwrites_another_watch(sessions):
    api = client(sessions)
    api.post("/api/watches", json={"toml": WATCH})
    assert api.post("/api/watches", json={"toml": WATCH}).status_code == 409  # a second "new"
    other = WATCH.replace('"cheap"', '"other"')
    api.post("/api/watches", json={"toml": other})
    renamed_onto = {"toml": WATCH, "replaces": "other"}
    assert api.post("/api/watches", json=renamed_onto).status_code == 409


def test_editing_updates_and_renames(sessions):
    api = client(sessions)
    api.post("/api/watches", json={"toml": WATCH})
    edited = WATCH.replace("value = 3", "value = 4")
    assert api.post("/api/watches", json={"toml": edited, "replaces": "cheap"}).status_code == 200
    renamed = edited.replace('"cheap"', '"cheaper"')
    api.post("/api/watches", json={"toml": renamed, "replaces": "cheap"})
    assert [(w["name"], w["toml"]) for w in api.get("/api/watches").json()] == [
        ("cheaper", renamed)
    ]
    missing = {"toml": WATCH, "replaces": "gone"}
    assert api.post("/api/watches", json=missing).status_code == 404


def test_runs_and_events_newest_first_and_filtered(sessions):
    now = datetime.now(UTC)
    with sessions() as s:
        for i, watch in enumerate(["a", "b", "a"]):
            s.add(Run(watch=watch, started_at=now, status="new", detail=str(i)))
            s.add(Event(watch=watch, key=str(i), record={"i": i}, reason="r", created_at=now))
        s.commit()
    api = client(sessions)
    assert [r["detail"] for r in api.get("/api/runs?watch=a").json()] == ["2", "0"]
    assert [e["record"] for e in api.get("/api/events?limit=2").json()] == [{"i": 2}, {"i": 1}]
    assert api.get("/api/events?limit=0").status_code == 422


def test_token_guards_every_api_route(sessions):
    api = client(sessions, token="s3cret")
    assert api.get("/api/watches").status_code == 401
    assert api.post("/api/try", json={"toml": WATCH}).status_code == 401
    assert api.get("/api/watches", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert api.get("/api/watches", headers={"Authorization": "Bearer s3cret"}).status_code == 200


def test_cli_runs_the_saved_watches_without_a_file(tmp_path, capsys):
    db = f"sqlite:///{tmp_path / 'm.db'}"
    sessions = connect(db)
    client(sessions).post("/api/watches", json={"toml": WATCH})
    assert main(["run", "--db", db], http=FakeHttp(PRICES)) == 0
    assert "cheap: new" in capsys.readouterr().out


def test_serve_refuses_to_listen_publicly_without_a_token(monkeypatch, tmp_path):
    monkeypatch.delenv("MONIVAHTI_TOKEN", raising=False)
    args = ["serve", "--host", "0.0.0.0", "--db", f"sqlite:///{tmp_path / 'm.db'}"]
    assert main(args, http=FakeHttp()) == 2
