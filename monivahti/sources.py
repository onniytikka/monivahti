"""Source plugins: fetch the raw data a watch looks at.

A source gets its params (the watch's `source` table) and an HTTP client with a
requests-style get(); tests pass a fake client, so no test touches the network.
"""

from typing import Any

from monivahti.plugins import plugin


@plugin("source", "http_json")
def http_json(params: dict, http) -> Any:
    """GET a URL and parse the JSON body. Params: url; optional query, headers, timeout."""
    response = http.get(
        params["url"],
        params=params.get("query"),
        headers=params.get("headers"),
        timeout=params.get("timeout", 10),
    )
    response.raise_for_status()  # a 404 or 500 is an error, not data to extract from
    return response.json()
