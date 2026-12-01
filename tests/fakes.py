"""Fakes shared by the tests: an HTTP client that answers from a queue."""


class FakeResponse:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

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
