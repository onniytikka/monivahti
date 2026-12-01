"""Source plugins: fetch the raw data a watch looks at.

A source gets its params (the watch's `source` table) and an HTTP client with a
requests-style get(); tests pass a fake client, so no test touches the network.
A source returns None for "no data yet", which is a normal state, not an error.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from monivahti.plugins import plugin


def now() -> datetime:
    """The current time; a function so tests can replace it."""
    return datetime.now(UTC)


def fill_dates(value: Any, tz: str) -> Any:
    """Replace {today} and {tomorrow} in a string with dates (YYYY-MM-DD) in time zone `tz`.
    Other values pass through. str.replace, not str.format, so other braces stay as they are."""
    if not isinstance(value, str):
        return value
    today = now().astimezone(ZoneInfo(tz)).date()
    return value.replace("{today}", today.isoformat()).replace(
        "{tomorrow}", (today + timedelta(days=1)).isoformat()
    )


@plugin("source", "http_json")
def http_json(params: dict, http) -> Any:
    """GET a URL and parse the JSON body.

    Params: url; optional query, headers, timeout, tz (for {today}/{tomorrow} in url and
    query values, default UTC) and empty_statuses (HTTP statuses that mean "no data yet",
    e.g. [404] for an API that answers 404 until the day's data is published).
    """
    tz = params.get("tz", "UTC")
    query = {k: fill_dates(v, tz) for k, v in (params.get("query") or {}).items()}
    response = http.get(
        fill_dates(params["url"], tz),
        params=query or None,
        headers=params.get("headers"),
        timeout=params.get("timeout", 10),
    )
    if response.status_code in params.get("empty_statuses", []):
        return None
    response.raise_for_status()  # any other 4xx or 5xx is an error, not data to extract from
    return response.json()
