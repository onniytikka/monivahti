"""Fakes shared by the tests: an HTTP client that answers from a queue."""


class FakeResponse:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status
        self.text = body if isinstance(body, str) else ""  # web pages and feeds are text
        self.content = self.text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.body


class FakeHttp:
    """Answers get() with queued bodies, one per call, and remembers what was asked.
    A queued (status, body) tuple answers with that status instead of the default."""

    def __init__(self, *bodies, status=200):
        self.bodies, self.status, self.calls = list(bodies), status, []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.bodies.pop(0)
        status, body = item if isinstance(item, tuple) else (self.status, item)
        return FakeResponse(body, status)


def run_one(watch, session, http):
    """Run a watch that should produce exactly one outcome, and return it."""
    from monivahti.runner import run_watch

    (outcome,) = run_watch(watch, session, http)
    return outcome
