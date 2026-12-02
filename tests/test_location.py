"""Following the user: locations from Telegram, the {lat}/{lon} placeholders, weather signals,
and event keys made of chosen fields."""

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from monivahti import location, sources
from monivahti.api import create_app
from monivahti.config import ConfigError, parse_watch_text
from monivahti.runner import run_watch, trace
from monivahti.store import State, connect, event_key
from monivahti.weather import weather_signals
from tests.test_telegram import FakeTelegram

MARBELLA = {"latitude": 36.51012, "longitude": -4.88262}
ESPOO = {"latitude": 60.20553, "longitude": 24.65591}
NOMINATIM_MARBELLA = {"address": {"town": "Marbella", "country_code": "es"}}
NOMINATIM_ESPOO = {"address": {"city": "Espoo", "country_code": "fi"}}


def updates(*messages, first_id=100):
    """getUpdates' answer: each item is (kind, chat id, location)."""
    result = []
    for n, (kind, chat, where) in enumerate(messages):
        result.append({"update_id": first_id + n, kind: {"chat": {"id": chat}, "location": where}})
    return {"ok": True, "result": result}


@pytest.fixture(autouse=True)
def telegram_env(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:x")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")


def test_a_shared_location_is_kept_rounded_with_its_place(session):
    http = FakeTelegram(NOMINATIM_MARBELLA, replies=[updates(("message", 42, MARBELLA))])
    assert location.refresh_from_telegram(session, http) == "location: now Marbella, ES"
    assert location.load(session) == {
        "lat": 36.51, "lon": -4.88, "place": "Marbella", "country": "ES"
    }  # fmt: skip
    assert http.posts[1][1]["text"] == "📍 Following you in Marbella, ES."
    assert session.get(State, "telegram_offset").value == {"next": 101}
    assert http.posts[0][1]["offset"] == 0


def test_only_the_owners_chat_moves_the_watches(session):
    http = FakeTelegram(replies=[updates(("message", 666, ESPOO))])
    assert location.refresh_from_telegram(session, http) == "location: no new location shared"
    assert location.load(session) is None
    assert session.get(State, "telegram_offset").value == {"next": 101}  # read, and skipped


def test_live_location_edits_count_and_small_moves_skip_the_lookup(session):
    nearby = {"latitude": 36.52, "longitude": -4.89}  # about 1.4 km away
    http = FakeTelegram(
        NOMINATIM_MARBELLA,
        replies=[
            updates(("message", 42, MARBELLA)),
            {"ok": True},  # the 📍 message
            updates(("edited_message", 42, nearby), first_id=101),
        ],
    )
    location.refresh_from_telegram(session, http)
    assert location.refresh_from_telegram(session, http) == "location: still Marbella"
    assert location.load(session)["lat"] == 36.52
    assert http.posts[2][1]["offset"] == 101  # asked only for newer messages
    assert len(http.posts) == 3  # no second 📍 message, and no second place lookup


def test_moving_to_another_city_says_so(session):
    http = FakeTelegram(
        NOMINATIM_MARBELLA,
        NOMINATIM_ESPOO,
        replies=[
            updates(("message", 42, MARBELLA)),
            {"ok": True},
            updates(("message", 42, MARBELLA), ("message", 42, ESPOO), first_id=101),
        ],
    )
    location.refresh_from_telegram(session, http)
    assert location.refresh_from_telegram(session, http) == "location: now Espoo, FI"


WEATHER_WATCH = """name = "weather-here"
key = ["signal", "date", "place"]
source = { type = "http_json", url = "https://api.open-meteo.com/v1/forecast", query = { latitude = "{lat}", longitude = "{lon}", timezone = "auto" } }
extract = { type = "weather_signals" }
condition = { type = "always" }
"""  # noqa: E501


def forecast(rain, t_max=None, gusts=None, snow=None, today=date(2026, 12, 2), past=10):
    """Open-Meteo's daily answer: `past` days before today, then the rest from today on."""
    n = len(rain)
    days = [(today + timedelta(days=i - past)).isoformat() for i in range(n)]
    return {
        "latitude": 36.5,
        "longitude": -4.875,
        "utc_offset_seconds": 3600,
        "daily_units": {"wind_gusts_10m_max": "m/s"},
        "daily": {
            "time": days,
            "precipitation_sum": rain,
            "snowfall_sum": snow or [0] * n,
            "temperature_2m_max": t_max or [15] * n,
            "temperature_2m_min": [8] * n,
            "wind_gusts_10m_max": gusts or [5] * n,
        },
    }


@pytest.fixture
def december_second(monkeypatch):
    monkeypatch.setattr(sources, "now", lambda: datetime(2026, 12, 2, 9, tzinfo=UTC))


def signals(data, **params):
    with location.using({"place": "Marbella", "country": "ES"}):
        return [(r["signal"], r["date"]) for r in weather_signals(data, {"type": "x", **params})]


def test_rain_after_a_dry_week(december_second):
    assert signals(forecast([0] * 10 + [0, 6.5, 0])) == [("rain after a dry spell", "2026-12-03")]
    # one wet day inside the last week: no message
    assert signals(forecast([0] * 6 + [3] + [0] * 3 + [0, 6.5, 0])) == []
    # drizzle under rain_mm doesn't count as the end of the dry spell
    assert signals(forecast([0] * 10 + [1.5, 0, 0])) == []


def test_drastic_changes(december_second):
    temps = [15] * 10 + [15, 4, 5]  # 11 degrees colder tomorrow
    gusts = [5] * 10 + [5, 5, 26]
    snow = [0] * 10 + [12, 0, 0]
    found = signals(forecast([0.2] * 13, t_max=temps, gusts=gusts, snow=snow))
    assert found == [
        ("heavy snow", "2026-12-02"),
        ("sharp change: colder", "2026-12-03"),
        ("strong wind gusts", "2026-12-04"),
    ]


def test_the_past_is_history_only(december_second):
    temps = [15] * 5 + [2] + [2] * 7  # the cold snap came a week ago
    assert signals(forecast([0.2] * 13, t_max=temps)) == []


def test_thresholds_can_be_changed(december_second):
    temps = [15] * 10 + [15, 10, 10]
    assert signals(forecast([0.2] * 13, t_max=temps)) == []
    assert signals(forecast([0.2] * 13, t_max=temps), swing_c=5) == [
        ("sharp change: colder", "2026-12-03")
    ]


def test_weather_follows_the_location_and_repeats_nothing(session, december_second):
    watch = parse_watch_text(WEATHER_WATCH)
    location.save(session, "location", {"lat": 36.51, "lon": -4.88, "place": "Marbella",
                                        "country": "ES"})  # fmt: skip
    first = forecast([0] * 10 + [0, 6.5, 0])
    revised = forecast([0] * 10 + [0, 9.0, 0])  # same rain, the next forecast says more
    http = FakeTelegram(first, revised)
    outcomes = run_watch(watch, session, http)
    assert [o.status for o in outcomes] == ["new"]
    assert outcomes[0].record["detail"] == "6.5 mm after 11 dry days"
    assert http.calls[0][1]["params"]["latitude"] == "36.51"
    assert [o.status for o in run_watch(watch, session, http)] == ["seen"]


def test_without_a_location_the_watch_waits(session):
    outcomes = run_watch(parse_watch_text(WEATHER_WATCH), session, FakeTelegram())
    assert outcomes[0].status == "no_data"
    assert "share your location with the Telegram bot" in outcomes[0].reason
    result = trace(parse_watch_text(WEATHER_WATCH), FakeTelegram(), session)
    assert result["status"] == "no_data" and result["stage"] == "source"


def test_key_fields_decide_what_is_the_same_event():
    a = {"signal": "heavy rain", "date": "2026-12-03", "detail": "21 mm"}
    b = {**a, "detail": "25 mm"}
    assert event_key("w", a) != event_key("w", b)
    assert event_key("w", a, ("signal", "date")) == event_key("w", b, ("signal", "date"))
    with pytest.raises(ConfigError, match="key must be a list"):
        parse_watch_text('key = "signal"\n' + WEATHER_WATCH.replace("key = ", "# "))


def test_the_dashboard_shows_where_watches_look():
    sessions = connect("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    api = TestClient(create_app(sessions, FakeTelegram(), static_dir=None))
    assert api.get("/api/location").json() is None
    with sessions() as s:
        location.save(s, "location", {"lat": 60.21, "lon": 24.66, "place": "Espoo",
                                      "country": "FI"})  # fmt: skip
        s.commit()
    shown = api.get("/api/location").json()
    assert shown["place"] == "Espoo" and shown["updated_at"].endswith("+00:00")
