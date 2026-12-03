"""Traffic near the user: official incident feeds, filtered to a radius around their location.

Two sources, one per country, both free and official, normalised to one shape so a single
extractor works for both:

    {"incidents": [{"id", "what", "where", "start", "end", "points": [[lat, lon], ...]}]}

A point may have a third item, a description of that spot ("A-7 km 1051, Marbella"); the
message then names the spot nearest the user instead of the incident's general `where`.

- `digitraffic`: Finland, Fintraffic's traffic announcements (accidents, closures, ferry
  stops), GeoJSON. Roadworks are a separate, long-running list and deliberately not included.
- `dgt_datex2`: Spain (except Catalonia and the Basque Country, which publish their own), the
  DGT's DATEX II XML: every situation on the roads, about a thousand, mostly roadworks, which
  are left out unless include_roadworks = true.

The extractor `nearby` keeps incidents with any point within `radius_km` of the user, nearest
first. A watch using it sets key = ["id"], so an incident is one message however often its
text is updated, and a `countries` list, so the Finnish feed isn't fetched in Spain.
"""

import re

from defusedxml import ElementTree

from monivahti import location
from monivahti.extractors import ExtractError
from monivahti.location import distance_km
from monivahti.plugins import plugin
from monivahti.sources import request

DIGITRAFFIC = "https://tie.digitraffic.fi/api/traffic-message/v2/traffic-announcements"


def coordinates(geometry) -> list[list[float]]:
    """Every [lat, lon] in a GeoJSON geometry of any type. GeoJSON writes [lon, lat]."""
    points = []

    def walk(value):
        if (
            isinstance(value, list)
            and len(value) >= 2
            and all(isinstance(v, int | float) for v in value[:2])
        ):
            points.append([value[1], value[0]])
        elif isinstance(value, list):
            for item in value:
                walk(item)

    if isinstance(geometry, dict):
        walk(geometry.get("coordinates", []))
        for part in geometry.get("geometries", []):  # GeometryCollection
            points.extend(coordinates(part))
    return points


def names(values) -> list[str]:
    """Digitraffic's `features` are names, either as strings or as {"name": ...}."""
    out = []
    for value in values or []:
        name = value.get("name") if isinstance(value, dict) else value
        if name:
            out.append(str(name))
    return out


@plugin("source", "digitraffic")
def digitraffic(params: dict, http) -> dict:
    """Finland's current traffic announcements. Digitraffic asks every client to name itself in
    a Digitraffic-User header."""
    response = request(
        {
            "url": params.get("url", DIGITRAFFIC),
            "query": {"includeAreaGeometry": "false"},
            "headers": {"Digitraffic-User": "monivahti", "Accept-Encoding": "gzip"},
            "timeout": params.get("timeout", 20),
        },
        http,
    )
    incidents = []
    for feature in response.json().get("features", []):
        props = feature.get("properties", {})
        announcement = (props.get("announcements") or [{}])[0]
        title = announcement.get("title", "").strip()
        timing = announcement.get("timeAndDuration") or {}
        # "Tie 110 välillä Salo - Turku, Salo.\nTarkempi paikka: Halikko." -> one line
        where = (announcement.get("location") or {}).get("description") or title
        until = timing.get("endTime") or (timing.get("estimatedDuration") or {}).get("informal")
        incidents.append(
            {
                "id": str(props.get("situationId", "")),
                "what": ", ".join(names(announcement.get("features"))) or title,
                "where": " ".join(where.split()),
                "start": timing.get("startTime"),
                "end": until,
                "points": coordinates(feature.get("geometry")),
            }
        )
    return {"incidents": incidents}


# ---- Spain: DGT, DATEX II ---------------------------------------------------------------------

DGT = "https://nap.dgt.es/datex2/v3/dgt/SituationPublication/datex2_v37.xml"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
# The detailed cause and management fields, in the order they read best in a message.
DETAILS = (
    "accidentType", "vehicleObstructionType", "obstructionType", "environmentalObstructionType",
    "poorEnvironmentType", "abnormalTrafficType", "infrastructureDamageType",
    "nonWeatherRelatedRoadConditionType", "roadMaintenanceType",
    "roadOrCarriagewayOrLaneManagementType",
)  # fmt: skip


def local(tag: str) -> str:
    """ "{http://levelC/schema/3/situation}causeType" -> "causeType". DATEX II spreads one
    record over five namespaces; matching local names keeps the parser readable."""
    return tag.rsplit("}", 1)[-1]


def words(camel: str) -> str:
    """ "vehicleStuck" -> "vehicle stuck": DATEX II's codes are readable once split."""
    return re.sub(r"(?<!^)(?=[A-Z])", " ", camel).lower()


def first(element, name: str) -> str | None:
    for e in element.iter():
        if local(e.tag) == name and e.text:
            return e.text.strip()
    return None


def situation(element, include_roadworks: bool) -> dict | None:
    records = [e for e in element if local(e.tag) == "situationRecord"]
    causes = {first(r, "causeType") for r in records}
    if not include_roadworks and causes <= {"roadMaintenance", None}:
        return None  # only roadworks (or nothing said): hundreds of these, all long-running
    labels = []
    for record in records:
        for name in DETAILS:
            value = first(record, name)
            if value and words(value) not in labels and value != "other":
                labels.append(words(value))
    # Each point (a section's from/to, or a single point) carries its own kilometre and town,
    # so a message can name the end that's near the user: one fog warning can cover 200 km.
    road = first(element, "roadName")
    points = []
    for holder in element.iter():
        coords = next((c for c in holder if local(c.tag) == "pointCoordinates"), None)
        if coords is None or not first(coords, "latitude") or not first(coords, "longitude"):
            continue
        km, town, province = (first(holder, n) for n in ("kilometerPoint", "municipality",
                                                          "province"))  # fmt: skip
        where = " ".join(x for x in (road, f"km {km}" if km else None) if x)
        if town:
            where += f", {town}" + (f" ({province})" if province and province != town else "")
        points.append([float(first(coords, "latitude")), float(first(coords, "longitude")), where])
    where = points[0][2] if points else ""
    ends = sorted(e.text for e in element.iter() if local(e.tag) == "overallEndTime" and e.text)
    return {
        "id": element.get("id", ""),
        "what": ", ".join(labels) or "incident",
        "where": where.strip(", ") or "location not given",
        "start": first(element, "overallStartTime"),
        "end": ends[-1] if ends else None,
        "points": points,
    }


@plugin("source", "dgt_datex2")
def dgt_datex2(params: dict, http) -> dict:
    """Spain's current road situations from the DGT. The file is several megabytes of XML, so
    it's parsed once here and only the useful part is kept. defusedxml, as for feeds: it's
    outside XML, and the standard parser accepts entity tricks that defusedxml refuses."""
    response = request({"url": params.get("url", DGT), "timeout": params.get("timeout", 60)}, http)
    root = ElementTree.fromstring(response.content)
    include = bool(params.get("include_roadworks", False))
    found = (situation(e, include) for e in root if local(e.tag) == "situation")
    return {"incidents": [s for s in found if s is not None]}


@plugin("extract", "nearby")
def nearby(data: dict, params: dict) -> list[dict]:
    """Incidents within radius_km (default 25) of the user's location, nearest first."""
    here = location.current()
    if here is None:
        raise ExtractError("no location yet: share your location with the Telegram bot")
    radius = params.get("radius_km", 25)
    found = []
    for incident in data.get("incidents", []):
        spots = [
            (distance_km(here, {"lat": point[0], "lon": point[1]}), point)
            for point in incident["points"]
        ]
        if spots:
            km, point = min(spots, key=lambda spot: spot[0])
            if km <= radius:
                where = point[2] if len(point) > 2 and point[2] else incident["where"]
                found.append((km, incident, where))
    found.sort(key=lambda item: item[0])
    return [
        {
            "id": incident["id"],
            "what": incident["what"],
            "where": where,
            "distance": f"{km:.0f} km away" if km >= 1 else "under 1 km away",
            "until": incident.get("end") or "",
        }
        for km, incident, where in found
    ]
