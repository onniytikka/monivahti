from datetime import UTC, datetime

import pytest

from monivahti import sources
from monivahti.runner import run_watch
from monivahti.sources import fill_dates, http_json
from tests.fakes import FakeHttp

LATE_EVENING = datetime(2026, 12, 1, 22, 30, tzinfo=UTC)  # already 2 December in Helsinki


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(sources, "now", lambda: LATE_EVENING)


def test_dates_are_taken_in_the_given_time_zone(clock):
    assert fill_dates("{today}/{tomorrow}", "UTC") == "2026-12-01/2026-12-02"
    assert fill_dates("{today}/{tomorrow}", "Europe/Helsinki") == "2026-12-02/2026-12-03"


def test_other_values_and_braces_are_left_alone(clock):
    assert fill_dates(3, "UTC") == 3
    assert fill_dates('{"a": 1} {other}', "UTC") == '{"a": 1} {other}'


def test_placeholders_in_url_and_query(clock):
    http = FakeHttp({"ok": True})
    params = {"url": "https://example.test/{today}", "query": {"date": "{tomorrow}", "n": 3}}
    http_json({**params, "tz": "Europe/Helsinki"}, http)
    url, kwargs = http.calls[0]
    assert url == "https://example.test/2026-12-02"
    assert kwargs["params"] == {"date": "2026-12-03", "n": 3}


def test_listed_status_means_no_data_other_errors_are_errors():
    params = {"url": "https://example.test", "empty_statuses": [404]}
    assert http_json(params, FakeHttp((404, {"error": "not yet"}))) is None
    with pytest.raises(RuntimeError, match="HTTP 500"):
        http_json(params, FakeHttp((500, {})))
    with pytest.raises(RuntimeError, match="HTTP 404"):
        http_json({"url": "https://example.test"}, FakeHttp((404, {})))


def test_no_data_is_a_normal_run(session, make_watch):
    watch = make_watch(
        source={"type": "http_json", "url": "https://x.test", "empty_statuses": [404]}
    )
    outcome = run_watch(watch, session, FakeHttp((404, {})))
    assert (outcome.status, outcome.reason) == ("no_data", "the source has no data yet")
