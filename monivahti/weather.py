"""Weather worth a message, from an Open-Meteo daily forecast: the extractor `weather_signals`.

Open-Meteo (open-meteo.com) is free without a key and covers the whole world, so one watch
works wherever the user is. Asked for some past days as well as the forecast, its daily data
says both what has been and what's coming, which is what "rain after a dry week" needs.

Each signal is one record: {signal, date, place, detail}. `detail` holds the numbers, which
change from run to run as the forecast is revised, so a watch using this sets
key = ["signal", "date", "place"]: the same rain on the same day is one message, however many
millimetres the next forecast says.
"""

from datetime import date, timedelta

from monivahti import location, sources
from monivahti.extractors import ExtractError
from monivahti.plugins import plugin

DAILY = "temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,wind_gusts_10m_max"

DEFAULTS = {
    "dry_days": 7,  # this many days in a row below dry_mm...
    "dry_mm": 1.0,  # ...(1 mm: the usual threshold for a "rain day")
    "rain_mm": 2.0,  # ...then a day with at least this much is "rain after a dry spell"
    "swing_c": 8.0,  # day-to-day change of the max or min temperature
    "heavy_rain_mm": 20.0,
    "snow_cm": 10.0,
    "gust_ms": 20.0,  # about 72 km/h: branches break, things blow over
}


def column(daily: dict, name: str) -> list:
    values = daily.get(name)
    if values is None:
        raise ExtractError(f"the forecast has no daily {name!r}: ask for daily={DAILY}")
    return values


@plugin("extract", "weather_signals")
def weather_signals(data: dict, params: dict) -> list[dict]:
    """Signals for today and the forecast days: rain after a dry spell, a sharp temperature
    change, heavy rain, heavy snow, strong gusts. Past days are used only as history."""
    p = {**DEFAULTS, **{k: v for k, v in params.items() if k != "type"}}
    daily = data.get("daily") or {}
    days = [date.fromisoformat(d) for d in column(daily, "time")]
    rain = column(daily, "precipitation_sum")
    snow = column(daily, "snowfall_sum")
    t_max = column(daily, "temperature_2m_max")
    t_min = column(daily, "temperature_2m_min")
    gusts = column(daily, "wind_gusts_10m_max")
    units = data.get("daily_units", {})
    gust_unit = units.get("wind_gusts_10m_max", "m/s")
    # Today is the place's own date: Open-Meteo answers in its time zone (timezone=auto) and
    # says how far that is from UTC. Earlier days are history only: no messages about the past.
    offset = timedelta(seconds=data.get("utc_offset_seconds", 0))
    today = (sources.now() + offset).date()
    first = next((i for i, d in enumerate(days) if d >= today), len(days))
    here = location.current() or {}
    place = ", ".join(x for x in (here.get("place"), here.get("country")) if x) or (
        f"{data.get('latitude')}, {data.get('longitude')}"
    )

    records = []

    def signal(i: int, name: str, detail: str) -> None:
        records.append(
            {"signal": name, "date": days[i].isoformat(), "place": place, "detail": detail}
        )

    for i in range(first, len(days)):
        if rain[i] is not None and rain[i] >= p["rain_mm"]:
            dry = 0
            for before in reversed(rain[:i]):
                if before is None or before >= p["dry_mm"]:
                    break
                dry += 1
            if dry >= p["dry_days"]:
                signal(i, "rain after a dry spell", f"{rain[i]:g} mm after {dry} dry days")
        if rain[i] is not None and rain[i] >= p["heavy_rain_mm"]:
            signal(i, "heavy rain", f"{rain[i]:g} mm")
        if snow[i] is not None and snow[i] >= p["snow_cm"]:
            signal(i, "heavy snow", f"{snow[i]:g} cm")
        if gusts[i] is not None and gusts[i] >= p["gust_ms"]:
            signal(i, "strong wind gusts", f"up to {gusts[i]:g} {gust_unit}")
        if i > 0:
            for label, series in (("max", t_max), ("min", t_min)):
                a, b = series[i - 1], series[i]
                if a is not None and b is not None and abs(b - a) >= p["swing_c"]:
                    way = "warmer" if b > a else "colder"
                    signal(
                        i,
                        f"sharp change: {way}",
                        f"{label} temperature {a:g} → {b:g} °C from the day before",
                    )
                    break  # one temperature message a day is enough
    return records
