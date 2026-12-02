"""The real API and built dashboard for the end-to-end tests, with a fake internet.

    python e2e/server.py [port]        (from web/, after npm run build)

Everything is real except the HTTP client: sources fetch from URLS below, so the tests are
the same every time and never touch the network. The database is a fresh temporary SQLite
file with one saved watch, two runs and one event, so every page has something to show.
"""

import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import uvicorn  # noqa: E402

from monivahti.api import WEB_DIST, create_app  # noqa: E402
from monivahti.store import Event, Run, SavedWatch, State, connect, event_key  # noqa: E402

PRICES = {
    "data": [
        {"hour": "08:00", "price": 2.5},
        {"hour": "09:00", "price": 7.1},
        {"hour": "10:00", "price": 1.9},
    ]
}
URLS = {"https://example.test/prices": (200, PRICES)}

SEEDED = """name = "cheap-hours"
source = { type = "http_json", url = "https://example.test/prices" }
extract = { type = "fields", each = "data", fields = { hour = "hour", price = "price" } }
condition = { type = "compare", field = "price", op = "<", value = 3 }
"""


class Response:
    def __init__(self, status: int, body):
        self.status_code, self.body = status, body
        self.text = body if isinstance(body, str) else ""
        self.content = self.text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.body


class FakeInternet:
    """A requests-style get() answering from URLS; any other URL is a 404."""

    def get(self, url, **kwargs):
        return Response(*URLS.get(url, (404, "not found")))


def seed(sessions):
    now = datetime.now(UTC)
    first = {"hour": "08:00", "price": 2.5}
    with sessions() as s:
        s.add(SavedWatch(name="cheap-hours", toml=SEEDED, updated_at=now))
        s.add(
            State(
                key="location",
                updated_at=now,
                value={"lat": 36.51, "lon": -4.88, "place": "Marbella", "country": "ES"},
            )
        )
        s.add(Run(watch="cheap-hours", started_at=now - timedelta(hours=1), status="new",
                  detail="1 new, 1 no_match"))  # fmt: skip
        s.add(Run(watch="cheap-hours", started_at=now, status="unchanged",
                  detail="the source returned the same data"))  # fmt: skip
        s.add(Event(watch="cheap-hours", key=event_key("cheap-hours", first), record=first,
                    reason="price 2.5 < 3", created_at=now - timedelta(hours=1)))  # fmt: skip
        s.commit()


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    db = Path(tempfile.mkdtemp(prefix="monivahti-e2e-")) / "e2e.db"
    sessions = connect(f"sqlite:///{db}")
    seed(sessions)
    app = create_app(sessions, FakeInternet(), static_dir=WEB_DIST)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
