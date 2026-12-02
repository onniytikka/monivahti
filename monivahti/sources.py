"""Source plugins: fetch the raw data a watch looks at.

A source gets its params (the watch's `source` table) and an HTTP client with a
requests-style get(); tests pass a fake client, so no test touches the network.
A source returns None for "no data yet", which is a normal state, not an error.

Shared params for every HTTP source: url, query, headers, timeout, tz (time zone for
{today}/{tomorrow} in the url and query values, default UTC) and empty_statuses (HTTP statuses
that mean "no data yet", e.g. [404]).
"""

from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from zoneinfo import ZoneInfo

from defusedxml import ElementTree

from monivahti.location import fill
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


def request(params: dict, http):
    """The shared GET for HTTP sources: the response, or None for an empty status."""
    tz = params.get("tz", "UTC")
    query = {k: fill(fill_dates(v, tz)) for k, v in (params.get("query") or {}).items()}
    response = http.get(
        fill(fill_dates(params["url"], tz)),
        params=query or None,
        headers=params.get("headers"),
        timeout=params.get("timeout", 10),
    )
    if response.status_code in params.get("empty_statuses", []):
        return None
    response.raise_for_status()  # any other 4xx or 5xx is an error, not data to extract from
    return response


@plugin("source", "http_json")
def http_json(params: dict, http) -> Any:
    """GET a URL and parse the JSON body."""
    response = request(params, http)
    return None if response is None else response.json()


# ---- web pages -------------------------------------------------------------------------------

SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "head"}
BLOCK_TAGS = set(
    "p div br li tr h1 h2 h3 h4 h5 h6 section article header footer "
    "table ul ol dt dd blockquote".split()
)


class TextOf(HTMLParser):
    """The readable text of an HTML document: no scripts or styles, one line per block."""

    def __init__(self):
        super().__init__(convert_charrefs=True)  # &amp; -> &
        self.parts: list[str] = []
        self.title: list[str] = []
        self.skipping = 0  # depth inside tags whose text isn't content
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in SKIP_TAGS:
            self.skipping += 1
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in SKIP_TAGS and self.skipping:
            self.skipping -= 1
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.skipping:
            # As in a browser, a line break in the HTML source is just a space; only block
            # elements start a new line.
            self.parts.append(data.replace("\n", " "))

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.parts).splitlines())
        return "\n".join(line for line in lines if line)


def html_text(html: str) -> tuple[str, str]:
    """(title, readable text) of an HTML string."""
    parser = TextOf()
    parser.feed(html)
    parser.close()
    return " ".join("".join(parser.title).split()), parser.text()


@plugin("source", "web_page")
def web_page(params: dict, http) -> dict | None:
    """GET an HTML page and keep its title and readable text (at most max_chars, default
    20,000: enough for a page's content, and a cap on what an LLM extractor is sent)."""
    response = request(params, http)
    if response is None:
        return None
    title, text = html_text(response.text)
    return {"url": params["url"], "title": title, "text": text[: params.get("max_chars", 20_000)]}


# ---- RSS and Atom feeds ----------------------------------------------------------------------

ATOM = "{http://www.w3.org/2005/Atom}"


def _text(element, path: str) -> str:
    found = element.find(path)
    return (found.text or "").strip() if found is not None else ""


def _atom_link(entry) -> str:
    links = entry.findall(f"{ATOM}link")
    preferred = [x for x in links if x.get("rel", "alternate") == "alternate"] or links
    return preferred[0].get("href", "") if preferred else ""


@plugin("source", "feed")
def feed(params: dict, http) -> dict | None:
    """GET an RSS 2.0 or Atom feed: {"title", "items": [{title, link, id, published, summary}]},
    in feed order (usually newest first), at most max_items (default 20). Parsed with
    defusedxml, because a feed is untrusted XML and the standard parser accepts entity tricks
    (e.g. "billion laughs") that defusedxml refuses."""
    response = request(params, http)
    if response is None:
        return None
    root = ElementTree.fromstring(response.content)
    limit = params.get("max_items", 20)
    if root.tag == f"{ATOM}feed":
        items = [
            {
                "title": _text(e, f"{ATOM}title"),
                "link": _atom_link(e),
                "id": _text(e, f"{ATOM}id"),
                "published": _text(e, f"{ATOM}published") or _text(e, f"{ATOM}updated"),
                "summary": html_text(_text(e, f"{ATOM}summary") or _text(e, f"{ATOM}content"))[1],
            }
            for e in root.findall(f"{ATOM}entry")[:limit]
        ]
        return {"title": _text(root, f"{ATOM}title"), "items": items}
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ValueError(f"not an RSS or Atom feed (root element <{root.tag}>)")
    items = [
        {
            "title": _text(i, "title"),
            "link": _text(i, "link"),
            "id": _text(i, "guid") or _text(i, "link"),
            "published": _text(i, "pubDate"),
            "summary": html_text(_text(i, "description"))[1],
        }
        for i in channel.findall("item")[:limit]
    ]
    return {"title": _text(channel, "title"), "items": items}
