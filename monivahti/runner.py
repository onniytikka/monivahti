"""Run watches: source -> extract -> condition -> (new record?) -> actions, and record it all."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from monivahti.config import Watch
from monivahti.plugins import get
from monivahti.store import Event, Run, event_key


@dataclass
class Outcome:
    watch: str
    status: str  # new, seen, no_match, no_data or error (dry runs: match instead of new/seen)
    reason: str = ""
    record: dict | None = field(default=None)


class NoData(Exception):
    """The source has nothing yet (e.g. tomorrow's prices aren't published): not an error."""


def check(watch: Watch, http) -> tuple[dict, bool, str]:
    """The pure part of a run: fetch, extract, evaluate. No storage, no actions."""
    data = get("source", watch.source["type"])(watch.source, http)
    if data is None:
        raise NoData("the source has no data yet")
    record = get("extract", watch.extract["type"])(data, watch.extract)
    matched, reason = get("condition", watch.condition["type"])(record, watch.condition)
    return record, matched, reason


def run_watch(watch: Watch, session: Session, http, now: datetime | None = None) -> Outcome:
    """Check one watch. A record that matches and hasn't been seen before runs the actions and
    is stored as an event. Actions run before the event is stored: if one fails, nothing is
    stored and the next run tries again, so a notification can repeat but is never lost."""
    started = now or datetime.now(UTC)
    try:
        record, matched, reason = check(watch, http)
        if not matched:
            outcome = Outcome(watch.name, "no_match", reason, record)
        else:
            key = event_key(watch.name, record)
            if session.scalar(select(Event.id).where(Event.key == key)) is not None:
                outcome = Outcome(watch.name, "seen", reason, record)
            else:
                for action in watch.actions:
                    get("action", action["type"])(watch, record, reason, action)
                session.add(Event(watch=watch.name, key=key, record=record, reason=reason,
                                  created_at=started))  # fmt: skip
                outcome = Outcome(watch.name, "new", reason, record)
    except NoData as exc:
        outcome = Outcome(watch.name, "no_data", str(exc))
    except Exception as exc:  # one broken watch must not stop the others; the run says why
        session.rollback()
        outcome = Outcome(watch.name, "error", f"{type(exc).__name__}: {exc}")
    session.add(
        Run(watch=watch.name, started_at=started, status=outcome.status, detail=outcome.reason)
    )
    session.commit()
    return outcome


def run_all(watches: list[Watch], session: Session, http) -> list[Outcome]:
    return [run_watch(w, session, http) for w in watches]


def dry_run(watch: Watch, http) -> Outcome:
    """What a run would see right now, without storing anything or running actions."""
    try:
        record, matched, reason = check(watch, http)
    except NoData as exc:
        return Outcome(watch.name, "no_data", str(exc))
    except Exception as exc:
        return Outcome(watch.name, "error", f"{type(exc).__name__}: {exc}")
    return Outcome(watch.name, "match" if matched else "no_match", reason, record)
