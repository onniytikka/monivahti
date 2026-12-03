"""Traffic near the user: the Digitraffic source, the radius filter and country gating."""

import json
from pathlib import Path

import pytest

from monivahti import location
from monivahti.config import ConfigError, parse_watch_text
from monivahti.runner import run_watch, trace
from monivahti.traffic import coordinates, dgt_datex2, digitraffic, nearby
from tests.fakes import FakeHttp

ESPOO = {"lat": 60.21, "lon": 24.66, "place": "Espoo", "country": "FI"}
MARBELLA = {"lat": 36.51, "lon": -4.88, "place": "Marbella", "country": "ES"}


def announcement(situation, lon, lat, title, features=(), end=None, geometry=None):
    """One feature shaped like Digitraffic's traffic-announcements answer."""
    return {
        "type": "Feature",
        "geometry": geometry or {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "situationId": situation,
            "announcements": [
                {
                    "title": title,
                    "location": {"description": f"{title} location"},
                    "features": [{"name": f} for f in features],
                    "timeAndDuration": {"startTime": "2026-12-02T17:30:00Z", "endTime": end},
                }
            ],
        },
    }


FEED = {
    "type": "FeatureCollection",
    "features": [
        # Kehä I in Espoo, about 3 km from ESPOO
        announcement("GUID1", 24.70, 60.23, "Tie 101, Espoo. Liikennetiedote.",
                     ["Onnettomuus", "Kaista suljettu"], end="2026-12-02T20:00:00Z"),
        # Salo, about 80 km away
        announcement("GUID2", 23.08, 60.39, "Tie 110, Salo. Liikennetiedote.", ["Liikennevalot"]),
        # a road section passing near Espoo, given as a line
        announcement("GUID3", 0, 0, "Tie 1, Kirkkonummi. Liikennetiedote.", [],
                     geometry={"type": "LineString",
                               "coordinates": [[24.40, 60.12], [24.55, 60.18]]}),
    ],
}  # fmt: skip

WATCH = """name = "traffic-fi"
countries = ["FI"]
key = ["id"]
source = { type = "digitraffic" }
extract = { type = "nearby", radius_km = 25 }
condition = { type = "always" }
"""


def test_coordinates_of_any_geometry_as_lat_lon():
    assert coordinates({"type": "Point", "coordinates": [24.7, 60.2]}) == [[60.2, 24.7]]
    multi = {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]], [[5, 6]]]}
    assert coordinates(multi) == [[2, 1], [4, 3], [6, 5]]
    assert coordinates(None) == []


def test_only_incidents_near_the_user_nearest_first(session):
    location.save(session, "location", ESPOO)
    outcomes = run_watch(parse_watch_text(WATCH), session, FakeHttp(FEED))
    records = [o.record for o in outcomes]
    assert [r["id"] for r in records] == ["GUID1", "GUID3"]
    assert records[0]["what"] == "Onnettomuus, Kaista suljettu"
    assert records[0]["distance"] == "3 km away"
    assert records[0]["until"] == "2026-12-02T20:00:00Z"
    assert records[1]["what"] == "Tie 1, Kirkkonummi. Liikennetiedote."  # no features: title


def test_digitraffic_is_asked_politely(session):
    http = FakeHttp(FEED)
    location.save(session, "location", ESPOO)
    trace(parse_watch_text(WATCH), http, session)
    url, kwargs = http.calls[0]
    assert url.startswith("https://tie.digitraffic.fi/api/traffic-message/v2/")
    assert kwargs["headers"]["Digitraffic-User"] == "monivahti"


def test_an_updated_incident_is_not_a_new_message(session):
    updated = {"features": [announcement("GUID1", 24.70, 60.23, "Tie 101, Espoo. Päivitys.",
                                         ["Onnettomuus"])]}  # fmt: skip
    watch = parse_watch_text(WATCH)
    location.save(session, "location", ESPOO)
    assert [o.status for o in run_watch(watch, session, FakeHttp(FEED))] == ["new", "new"]
    assert [o.status for o in run_watch(watch, session, FakeHttp(updated))] == ["seen"]


def test_watches_for_another_country_wait_without_fetching(session):
    location.save(session, "location", MARBELLA)
    http = FakeHttp(FEED)
    (outcome,) = run_watch(parse_watch_text(WATCH), session, http)
    assert (outcome.status, outcome.reason) == ("skipped", "only in FI; you're in ES")
    assert http.calls == []  # the Finnish feed isn't even fetched
    result = trace(parse_watch_text(WATCH), http, session)
    assert result["status"] == "no_data" and "only in FI" in result["error"]


def test_a_move_reconsiders_the_same_feed(session):
    """The feed can be byte-for-byte the same after a move; the run must not skip it as
    "unchanged", since other incidents are near now."""
    watch = parse_watch_text(WATCH.replace("radius_km = 25", "radius_km = 5"))
    location.save(session, "location", {**ESPOO, "lat": 60.39, "lon": 23.08, "place": "Salo"})
    assert [o.record["id"] for o in run_watch(watch, session, FakeHttp(FEED))] == ["GUID2"]
    location.save(session, "location", ESPOO)
    assert [o.record["id"] for o in run_watch(watch, session, FakeHttp(FEED))] == ["GUID1"]


def test_nearby_needs_a_location():
    with pytest.raises(Exception, match="share your location"):
        nearby(FEED, {})


def test_countries_must_be_codes():
    with pytest.raises(ConfigError, match="two-letter codes"):
        parse_watch_text(WATCH.replace('["FI"]', '["Finland"]'))
    assert parse_watch_text(WATCH.replace('["FI"]', '["fi"]')).countries == ("FI",)


# ---- real samples (tests/data): cut from the live feeds on 3 Dec 2026, coordinates trimmed ----

DATA = Path(__file__).parent / "data"


class FileResponse:
    def __init__(self, path):
        self.content = path.read_bytes()
        self.status_code = 200

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        pass


class FileHttp:
    def __init__(self, name):
        self.path, self.calls = DATA / name, []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FileResponse(self.path)


def test_digitraffic_real_answer():
    (first, *_) = digitraffic({}, FileHttp("digitraffic_sample.json"))["incidents"]
    assert first["id"] == "GUID50474378"
    assert first["what"].startswith("Ajokaista suljettu liikenteeltä, Raskaan ajoneuvon")
    assert first["where"].startswith("Tie 815 välillä Maikkula - lentoasema. Tarkempi paikka:")
    assert first["end"] == "1 - 3 tuntia"  # no end time, only an estimate
    assert first["points"][0] == [64.942898, 25.454309]


def test_dgt_real_answer_leaves_out_roadworks():
    incidents = dgt_datex2({}, FileHttp("dgt_sample.xml"))["incidents"]
    by_id = {i["id"]: i for i in incidents}
    assert "2816645" not in by_id  # a roadworks-only situation
    accident = by_id["19403469"]
    assert accident["what"] == "accident, lane closures"
    assert accident["points"][0] == [42.82866, -8.748287, "CG-1.5 km 17.2, Rois (A Coruña)"]
    assert [i["what"] for i in incidents if i["id"] != "19403469"][0]  # every one says what
    with_roadworks = dgt_datex2({"include_roadworks": True}, FileHttp("dgt_sample.xml"))
    assert "2816645" in {i["id"] for i in with_roadworks["incidents"]}


def test_a_long_incident_names_the_spot_near_the_user():
    long_fog = {"incidents": [{
        "id": "f", "what": "fog", "where": "A-4", "end": None,
        "points": [[38.6, -3.6, "A-4 km 230, Viso del Marqués"],
                   [40.39, -3.69, "A-4 km 4, Madrid"]],
    }]}  # fmt: skip
    with location.using({"lat": 40.42, "lon": -3.70}):
        (record,) = nearby(long_fog, {"radius_km": 10})
    assert record["where"] == "A-4 km 4, Madrid"
    assert record["distance"] == "3 km away"
