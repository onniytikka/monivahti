"""The Telegram action, quiet start and per-record action failures, against a fake Bot API."""

import pytest
from sqlalchemy import select

from monivahti import actions
from monivahti.cli import main
from monivahti.config import ConfigError, parse_watch_text
from monivahti.runner import run_watch
from monivahti.store import Event
from tests.fakes import FakeHttp

TOKEN = "123456:SECRET-token"
WATCH = """name = "cheap"
source = { type = "http_json", url = "https://example.test/price" }
extract = { type = "fields", each = "data", fields = { hour = "hour", price = "price" } }
condition = { type = "compare", field = "price", op = "<", value = 3 }
actions = [{ type = "telegram" }]
"""
PRICES = {"data": [{"hour": "08:00", "price": 2.5}, {"hour": "10:00", "price": 1.9}]}


class FakeTelegram(FakeHttp):
    """GETs answer from the queue like FakeHttp; POSTs are Bot API calls, answered from
    `replies` (default: ok) and remembered in `posts`."""

    def __init__(self, *bodies, replies=()):
        super().__init__(*bodies)
        self.replies, self.posts = list(replies), []

    def post(self, url, json=None, **kwargs):
        self.posts.append((url, json))
        reply = self.replies.pop(0) if self.replies else {"ok": True, "result": {}}
        if isinstance(reply, Exception):
            raise reply
        return Response(reply)


class Response:
    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


@pytest.fixture(autouse=True)
def telegram_env(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(actions, "sleep", lambda seconds: SLEPT.append(seconds))
    SLEPT.clear()


SLEPT = []


def events(session):
    return [e.record["hour"] for e in session.scalars(select(Event).order_by(Event.id))]


def test_each_new_match_is_one_plain_text_message(session):
    http = FakeTelegram(PRICES)
    outcomes = run_watch(parse_watch_text(WATCH), session, http)
    assert [o.status for o in outcomes] == ["new", "new"]
    url, payload = http.posts[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert payload["chat_id"] == "42" and "parse_mode" not in payload
    assert payload["text"] == "🔔 cheap\nprice 2.5 < 3\n\nhour: 08:00\nprice: 2.5"


def test_a_failed_send_repeats_only_that_record(session):
    refused = {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
    http = FakeTelegram(PRICES, PRICES, replies=[{"ok": True}, refused])
    first = run_watch(parse_watch_text(WATCH), session, http)
    assert [o.status for o in first] == ["new", "error"]
    assert "chat not found" in first[1].reason
    assert events(session) == ["08:00"]  # the one that was sent is never sent again
    second = run_watch(parse_watch_text(WATCH), session, http)
    assert [o.status for o in second] == ["seen", "new"]  # not skipped as "unchanged"
    assert len(http.posts) == 3


def test_errors_never_contain_the_token(session):
    # requests puts the URL in its errors, and the token is part of the URL.
    leak = ConnectionError(f"Max retries exceeded with url: /bot{TOKEN}/sendMessage")
    http = FakeTelegram(PRICES, replies=[leak, leak])
    outcomes = run_watch(parse_watch_text(WATCH), session, http)
    assert all(o.status == "error" for o in outcomes)
    assert all(TOKEN not in o.reason and "SECRET" not in o.reason for o in outcomes)
    assert "ConnectionError talking to Telegram" in outcomes[0].reason


def test_waits_when_telegram_says_slow_down(session):
    slow = {"ok": False, "error_code": 429, "parameters": {"retry_after": 3}}
    http = FakeTelegram(PRICES, replies=[slow, {"ok": True}])
    assert [o.status for o in run_watch(parse_watch_text(WATCH), session, http)] == ["new"] * 2
    assert SLEPT == [3] and len(http.posts) == 3


def test_missing_token_or_chat_is_a_clear_error(session, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    outcome = run_watch(parse_watch_text(WATCH), session, FakeTelegram(PRICES))[0]
    assert "TELEGRAM_BOT_TOKEN is not set" in outcome.reason
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.delenv("TELEGRAM_CHAT_ID")
    outcome = run_watch(parse_watch_text(WATCH), session, FakeTelegram(PRICES))[0]
    assert "no chat" in outcome.reason


def test_a_chat_id_in_the_watch_wins(session):
    http = FakeTelegram(PRICES)
    watch = WATCH.replace('{ type = "telegram" }', '{ type = "telegram", chat_id = "-100" }')
    run_watch(parse_watch_text(watch), session, http)
    assert http.posts[0][1]["chat_id"] == "-100"


def test_the_token_cannot_be_written_into_a_watch():
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN"):
        parse_watch_text(WATCH.replace('type = "telegram"', 'type = "telegram", token = "x"'))
    with pytest.raises(ConfigError, match="unknown setting"):
        parse_watch_text(WATCH.replace('type = "telegram"', 'type = "telegram", chat = "x"'))


def test_long_messages_are_cut_to_telegrams_limit():
    watch = parse_watch_text(WATCH)
    text = actions.telegram_text(watch, {"summary": "x" * 5000}, "reason")
    assert len(text) == 4096 and text.endswith("…")


def test_quiet_start_records_the_first_run_without_sending(session):
    quiet = parse_watch_text("quiet_start = true\n" + WATCH)
    later = {"data": PRICES["data"] + [{"hour": "12:00", "price": 0.5}]}
    http = FakeTelegram(PRICES, later)
    first = run_watch(quiet, session, http)
    assert [o.status for o in first] == ["new", "new"] and not http.posts
    assert first[0].reason.endswith("(quiet start: not sent)")
    second = run_watch(quiet, session, http)
    assert [o.status for o in second] == ["seen", "seen", "new"] and len(http.posts) == 1


def test_quiet_start_must_be_a_boolean():
    with pytest.raises(ConfigError, match="quiet_start"):
        parse_watch_text('quiet_start = "yes"\n' + WATCH)


def test_setup_finds_the_chat_and_sends_a_test(capsys, monkeypatch):
    monkeypatch.delenv("TELEGRAM_CHAT_ID")
    updates = {"ok": True, "result": [{"message": {"chat": {"id": 42, "first_name": "Onni"}}}]}
    http = FakeTelegram(replies=[updates, {"ok": True}])
    assert main(["telegram-setup"], http=http) == 0
    out = capsys.readouterr().out
    assert "42\tOnni" in out and "TELEGRAM_CHAT_ID=42" in out
    assert http.posts[1][1] == {"chat_id": 42, "text": "Monivahti is connected."}


def test_setup_without_messages_says_what_to_do(capsys):
    http = FakeTelegram(replies=[{"ok": True, "result": []}])
    assert main(["telegram-setup"], http=http) == 1
    assert "send it any message" in capsys.readouterr().out
