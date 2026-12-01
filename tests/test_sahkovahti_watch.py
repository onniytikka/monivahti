"""The example watch on Sähkövahti, tested against the shape of its /cheapest response.

CHEAPEST copies the keys Sähkövahti's route returns (app/api/routes.py, `cheapest()`, at
commit 7693776). If Sähkövahti changes its response, this is the test that should be
updated first: it documents what Monivahti relies on (a consumer-side contract test).
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from monivahti import sources
from monivahti.config import load_watches
from tests.fakes import FakeHttp, run_one

WATCH = load_watches(Path(__file__).parent.parent / "watches" / "sahkovahti.toml")[0]


def cheapest(average_c_kwh: float, date: str = "2026-12-02") -> dict:
    return {
        "area": "fi",
        "date": date,
        "hours": 3,
        "starts_at": "2026-12-02T01:00:00+00:00",
        "ends_at": "2026-12-02T04:00:00+00:00",
        "average_eur_mwh": average_c_kwh * 10,
        "average_c_kwh": average_c_kwh,
        "prices": [],  # Monivahti doesn't use the individual prices
    }


@pytest.fixture(autouse=True)
def clock(monkeypatch):  # 1 December, 16:00 in Helsinki: tomorrow's prices are out
    monkeypatch.setattr(sources, "now", lambda: datetime(2026, 12, 1, 14, 0, tzinfo=UTC))


def test_asks_for_tomorrow_in_finnish_time(session):
    http = FakeHttp(cheapest(2.1))
    run_one(WATCH, session, http)
    url, kwargs = http.calls[0]
    assert url == "http://localhost:8000/cheapest"
    assert kwargs["params"] == {"hours": 3, "date": "2026-12-02"}


def test_cheap_day_fires_once(session):
    http = FakeHttp(cheapest(2.1), cheapest(2.1))
    first, second = run_one(WATCH, session, http), run_one(WATCH, session, http)
    assert (first.status, first.reason) == ("new", "average_c_kwh 2.1 <= 5")
    assert first.record == {
        "date": "2026-12-02",
        "starts_at": "2026-12-02T01:00:00+00:00",
        "ends_at": "2026-12-02T04:00:00+00:00",
        "average_c_kwh": 2.1,
    }
    assert second.status == "unchanged"  # Sähkövahti answered exactly the same


def test_expensive_day_does_not_fire(session):
    assert run_one(WATCH, session, FakeHttp(cheapest(9.8))).status == "no_match"


def test_before_prices_are_published_there_is_no_data(session):
    error_body = {"error": "not enough prices stored for 2026-12-02"}
    assert run_one(WATCH, session, FakeHttp((404, error_body))).status == "no_data"


def test_bad_request_is_still_an_error(session):
    outcome = run_one(WATCH, session, FakeHttp((400, {"error": "hours must be ..."})))
    assert outcome.status == "error"
