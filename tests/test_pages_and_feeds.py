import pytest
from defusedxml import EntitiesForbidden

from monivahti.sources import feed, html_text, web_page
from tests.fakes import FakeHttp, run_one

PAGE = """<!doctype html><html><head><title> Kulmakellari &amp; friends </title>
<style>body { color: red }</style><script>track("visit")</script></head>
<body><nav>Home</nav><h1>Jazz Night</h1><p>Friday 15 January 2027.
   Tickets <b>€12</b>.</p><!-- hidden note --><ul><li>Doors 19:00</li></ul></body></html>"""

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Releases</title>
<item><title>v2.0</title><link>https://example.test/v2</link><guid>tag-2</guid>
<pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
<description>&lt;p&gt;Big &lt;b&gt;news&lt;/b&gt;&lt;/p&gt;</description></item>
<item><title>v1.9</title><link>https://example.test/v19</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">
<title>Flask releases</title>
<entry><title>3.2.0</title><id>tag:github.com,2008:Repository/1/3.2.0</id>
<link rel="alternate" type="text/html" href="https://github.com/pallets/flask/releases/tag/3.2.0"/>
<updated>2026-11-30T12:00:00Z</updated>
<content type="html">&lt;p&gt;Notes&lt;/p&gt;</content></entry>
</feed>"""

BOMB = """<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>
<rss><channel><title>&lol2;</title></channel></rss>"""


def test_html_text_keeps_readable_text_only():
    title, text = html_text(PAGE)
    assert title == "Kulmakellari & friends"
    assert text == "Home\nJazz Night\nFriday 15 January 2027. Tickets €12.\nDoors 19:00"
    assert "track" not in text and "color" not in text and "hidden" not in text


def test_web_page_source_and_its_text_limit():
    page = web_page({"url": "https://example.test/events", "max_chars": 15}, FakeHttp(PAGE))
    assert page == {"url": "https://example.test/events", "title": "Kulmakellari & friends",
                    "text": "Home\nJazz Night"}  # fmt: skip


def test_rss_feed():
    data = feed({"url": "https://example.test/rss"}, FakeHttp(RSS))
    assert data["title"] == "Releases"
    first, second = data["items"]
    assert first == {
        "title": "v2.0",
        "link": "https://example.test/v2",
        "id": "tag-2",
        "published": "Tue, 01 Dec 2026 10:00:00 GMT",
        "summary": "Big news",
    }
    assert second["id"] == "https://example.test/v19"  # no guid: the link identifies it


def test_atom_feed():
    data = feed({"url": "https://example.test/atom", "max_items": 5}, FakeHttp(ATOM))
    (item,) = data["items"]
    assert data["title"] == "Flask releases"
    assert item["link"] == "https://github.com/pallets/flask/releases/tag/3.2.0"
    assert (item["published"], item["summary"]) == ("2026-11-30T12:00:00Z", "Notes")


def test_feed_refuses_entity_tricks():
    with pytest.raises(EntitiesForbidden):
        feed({"url": "https://example.test/bomb"}, FakeHttp(BOMB))


def test_feed_rejects_other_xml():
    with pytest.raises(ValueError, match="not an RSS or Atom feed"):
        feed({"url": "https://example.test/x"}, FakeHttp("<html></html>"))


def test_a_feed_watch_fires_once_per_new_item(session, make_watch):
    from monivahti.runner import run_watch

    watch = make_watch(
        source={"type": "feed", "url": "https://example.test/rss"},
        extract={"type": "fields", "each": "items", "fields": {"title": "title", "id": "id"}},
        condition={"type": "always"},
    )
    newer = RSS.replace("<item>", "<item><title>v2.1</title><guid>tag-21</guid></item><item>", 1)
    http = FakeHttp(RSS, newer)
    first = run_watch(watch, session, http)
    assert [o.status for o in first] == ["new", "new"]
    second = run_watch(watch, session, http)
    assert [(o.status, o.record["id"]) for o in second] == [
        ("new", "tag-21"), ("seen", "tag-2"), ("seen", "https://example.test/v19")
    ]  # fmt: skip


def test_page_watch_reports_unchanged_page(session, make_watch):
    watch = make_watch(
        source={"type": "web_page", "url": "https://example.test/events"},
        extract={"type": "fields", "fields": {"title": "title"}},
        condition={"type": "always"},
    )
    http = FakeHttp(PAGE, PAGE)
    assert run_one(watch, session, http).status == "new"
    assert run_one(watch, session, http).status == "unchanged"
