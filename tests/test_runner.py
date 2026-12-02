from sqlalchemy import func, select

from monivahti.plugins import REGISTRY, plugin
from monivahti.runner import dry_run
from monivahti.store import Event, Run, event_key
from tests.fakes import FakeHttp, run_one

SENT = []  # what the test action received, in order
FAIL = {"next": False}


@plugin("action", "record")
def record_action(watch, record, reason, params, http=None):
    if FAIL["next"]:
        FAIL["next"] = False
        raise ConnectionError("notification service down")
    SENT.append((watch.name, record, reason))


def setup_function():
    SENT.clear()
    FAIL["next"] = False


def body(price):
    return {"data": [{"price": price}]}


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_new_matching_record_runs_actions_and_is_stored(session, make_watch):
    outcome = run_one(make_watch(), session, FakeHttp(body(2.0)))
    assert (outcome.status, outcome.reason, outcome.record) == (
        "new",
        "price 2.0 < 3",
        {"price": 2.0},
    )
    assert SENT == [("price", {"price": 2.0}, "price 2.0 < 3")]
    event = session.scalars(select(Event)).one()
    assert event.key == event_key("price", {"price": 2.0}) and event.record == {"price": 2.0}


def test_same_record_twice_triggers_once(session, make_watch):
    # The second answer differs (a new "updated" field) but the record is the same: "seen".
    http = FakeHttp(body(2.0), {**body(2.0), "updated": "later"}, body(1.5))
    statuses = [run_one(make_watch(), session, http).status for _ in range(3)]
    assert statuses == ["new", "seen", "new"]  # a different record is new again
    assert [s[1] for s in SENT] == [{"price": 2.0}, {"price": 1.5}]
    assert count(session, Event) == 2 and count(session, Run) == 3


def test_record_that_does_not_match_is_not_an_event(session, make_watch):
    outcome = run_one(make_watch(), session, FakeHttp(body(5.0)))
    assert (outcome.status, outcome.reason) == ("no_match", "not price 5.0 < 3")
    assert SENT == [] and count(session, Event) == 0


def test_errors_are_recorded_and_stop_nothing_else(session, make_watch):
    outcome = run_one(make_watch(), session, FakeHttp({"unexpected": True}))
    assert outcome.status == "error" and "no key 'data'" in outcome.reason
    run = session.scalars(select(Run)).one()
    assert (run.status, run.detail) == ("error", outcome.reason)


def test_http_error_is_a_run_error(session, make_watch):
    outcome = run_one(make_watch(), session, FakeHttp(body(2.0), status=503))
    assert outcome.status == "error" and "HTTP 503" in outcome.reason


def test_failed_action_is_retried_on_the_next_run(session, make_watch):
    FAIL["next"] = True
    first = run_one(make_watch(), session, FakeHttp(body(2.0)))
    assert first.status == "error" and "notification service down" in first.reason
    assert count(session, Event) == 0  # not stored, so not forgotten
    second = run_one(make_watch(), session, FakeHttp(body(2.0)))
    assert second.status == "new" and len(SENT) == 1


def test_watches_with_the_same_record_are_separate(session, make_watch):
    http = FakeHttp(body(2.0), body(2.0))
    assert run_one(make_watch(name="a"), session, http).status == "new"
    assert run_one(make_watch(name="b"), session, http).status == "new"


def test_identical_source_data_skips_extraction(session, make_watch):
    http = FakeHttp(body(5.0), body(5.0), body(2.0))
    statuses = [run_one(make_watch(), session, http).status for _ in range(3)]
    assert statuses == ["no_match", "unchanged", "new"]


def test_after_a_failed_run_the_same_data_is_processed_again(session, make_watch):
    FAIL["next"] = True
    http = FakeHttp(body(2.0), body(2.0))
    assert run_one(make_watch(), session, http).status == "error"
    assert run_one(make_watch(), session, http).status == "new"  # not skipped as unchanged


def test_source_gets_its_params(session, make_watch):
    http = FakeHttp(body(2.0))
    source = {
        "type": "http_json",
        "url": "https://example.test/p",
        "query": {"area": "fi"},
        "timeout": 3,
    }
    run_one(make_watch(source=source), session, http)
    assert http.calls == [
        ("https://example.test/p", {"params": {"area": "fi"}, "headers": None, "timeout": 3})
    ]


def test_dry_run_stores_nothing_and_runs_no_actions(session, make_watch):
    (outcome,) = dry_run(make_watch(), FakeHttp(body(2.0)))
    assert (outcome.status, outcome.record) == ("match", {"price": 2.0})
    assert SENT == [] and count(session, Run) == 0


def test_the_test_action_is_registered():
    assert REGISTRY["action"]["record"] is record_action
