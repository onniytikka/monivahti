"""Run watches: source -> (changed?) -> extract -> for each record: condition -> new? -> actions.

A run stores one Run row; each record that matches and is new also stores an Event.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from monivahti import location
from monivahti.config import Watch
from monivahti.plugins import get
from monivahti.store import Event, Run, event_key

# How a run is summarised when its records ended differently: the most important status wins.
PRIORITY = ["error", "new", "seen", "no_match", "unchanged", "no_data", "skipped"]


@dataclass
class Outcome:
    watch: str
    # new, seen, no_match, unchanged, no_data, skipped or error (dry runs: match, no_match)
    status: str
    reason: str = ""
    record: dict | None = None


class Skipped(Exception):
    """The watch doesn't apply where the user is (its `countries` don't include it)."""


def check_country(watch: Watch) -> None:
    if not watch.countries:
        return
    here = location.current()
    if here is None:
        raise Skipped(f"only in {', '.join(watch.countries)}, and no location shared yet")
    if here.get("country") not in watch.countries:
        raise Skipped(f"only in {', '.join(watch.countries)}; you're in {here.get('country')}")


class NoData(Exception):
    """The source has nothing yet (e.g. tomorrow's prices aren't published): not an error."""


def fetch(watch: Watch, http):
    try:
        data = get("source", watch.source["type"])(watch.source, http)
    except location.NoLocation as exc:
        raise NoData(str(exc)) from None
    if data is None:
        raise NoData("the source has no data yet")
    return data


def extract(watch: Watch, data) -> list[dict]:
    """The extractor's records; a plugin may return one record or a list of them."""
    records = get("extract", watch.extract["type"])(data, watch.extract)
    return records if isinstance(records, list) else [records]


def evaluate(watch: Watch, record: dict) -> tuple[bool, str]:
    return get("condition", watch.condition["type"])(record, watch.condition)


def source_hash(data) -> str:
    """A fingerprint of what the source returned, to skip work when nothing changed."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def summary(outcomes: list[Outcome]) -> tuple[str, str]:
    """(status, detail) for the Run row: the top status, and the reason or the counts."""
    if len(outcomes) == 1:
        return outcomes[0].status, outcomes[0].reason
    counts = {s: sum(o.status == s for o in outcomes) for s in PRIORITY}
    status = next(s for s in PRIORITY if counts[s])
    return status, ", ".join(f"{n} {s}" for s, n in counts.items() if n)


def run_watch(watch: Watch, session: Session, http, now: datetime | None = None) -> list[Outcome]:
    """Check one watch, with the user's last shared location for its {lat}/{lon} placeholders."""
    with location.using(location.load(session)):
        return check(watch, session, http, now)


def check(watch: Watch, session: Session, http, now: datetime | None = None) -> list[Outcome]:
    """Check one watch. Each record that matches and hasn't been seen before runs the actions and
    is stored as an event. Actions run before the event is stored: if one fails, that record's
    event isn't stored and the next run tries it again, so a notification can repeat but is
    never lost (at-least-once delivery).

    If the source returns exactly what it did at the last run that didn't fail, extraction is
    skipped ("unchanged"): no new record is possible, and an LLM extractor isn't called."""
    started = now or datetime.now(UTC)
    fingerprint = None
    try:
        check_country(watch)
        data = fetch(watch, http)
        # With the location: the same nationwide feed means something else in another town.
        fingerprint = source_hash({"data": data, "location": location.current()})
        last = session.scalars(
            select(Run).where(Run.watch == watch.name).order_by(Run.id.desc()).limit(1)
        ).first()
        if last is not None and last.source_hash == fingerprint and last.status != "error":
            outcomes = [Outcome(watch.name, "unchanged", "the source returned the same data")]
        else:
            act = not (watch.quiet_start and first_run(watch, session))
            outcomes = [
                handle(watch, record, session, started, http, act)
                for record in extract(watch, data)
            ]
            outcomes = outcomes or [Outcome(watch.name, "no_match", "nothing to extract")]
    except NoData as exc:
        outcomes = [Outcome(watch.name, "no_data", str(exc))]
    except Skipped as exc:
        outcomes = [Outcome(watch.name, "skipped", str(exc))]
    except Exception as exc:  # one broken watch must not stop the others; the run says why
        session.rollback()
        fingerprint = None  # a failed run never lets the next one skip as "unchanged"
        outcomes = [Outcome(watch.name, "error", f"{type(exc).__name__}: {exc}")]
    status, detail = summary(outcomes)
    session.add(
        Run(
            watch=watch.name,
            started_at=started,
            status=status,
            detail=detail,
            source_hash=fingerprint,
        )
    )
    session.commit()
    return outcomes


def first_run(watch: Watch, session: Session) -> bool:
    """No run of this watch has got past fetching and extracting yet."""
    done = select(Run.id).where(Run.watch == watch.name, Run.status.not_in(["error", "no_data"]))
    return session.scalar(done.limit(1)) is None


def handle(
    watch: Watch,
    record: dict,
    session: Session,
    started: datetime,
    http=None,
    act: bool = True,
) -> Outcome:
    """One record: condition, de-duplication, actions, event.

    A failing action makes only this record an error: its event isn't stored, so the next run
    sends it again, while records whose actions worked are stored and never repeat."""
    matched, reason = evaluate(watch, record)
    if not matched:
        return Outcome(watch.name, "no_match", reason, record)
    key = event_key(watch.name, record, watch.key)
    stored = session.scalar(select(Event.id).where(Event.key == key)) is not None
    in_this_run = any(isinstance(e, Event) and e.key == key for e in session.new)
    if stored or in_this_run:  # the same record twice in one feed counts once
        return Outcome(watch.name, "seen", reason, record)
    for action in watch.actions if act else ():
        try:
            get("action", action["type"])(watch, record, reason, action, http)
        except Exception as exc:
            detail = f"{action['type']} action failed: {type(exc).__name__}: {exc}"
            return Outcome(watch.name, "error", detail, record)
    session.add(Event(watch=watch.name, key=key, record=record, reason=reason, created_at=started))
    detail = reason if act else f"{reason} (quiet start: not sent)"
    return Outcome(watch.name, "new", detail, record)


def run_all(watches: list[Watch], session: Session, http) -> list[Outcome]:
    return [o for w in watches for o in run_watch(w, session, http)]


def dry_run(watch: Watch, http) -> list[Outcome]:
    """What a run would see right now, without storing anything or running actions."""
    try:
        records = extract(watch, fetch(watch, http))
        results = [(record, *evaluate(watch, record)) for record in records]
    except NoData as exc:
        return [Outcome(watch.name, "no_data", str(exc))]
    except Exception as exc:
        return [Outcome(watch.name, "error", f"{type(exc).__name__}: {exc}")]
    outcomes = [Outcome(watch.name, "match" if m else "no_match", why, r) for r, m, why in results]
    return outcomes or [Outcome(watch.name, "no_match", "nothing to extract")]


PREVIEW_CHARS = 5000


def preview(data) -> str:
    """What the source returned, as text a person can read, cut to PREVIEW_CHARS."""
    text = data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False)
    if len(text) > PREVIEW_CHARS:
        text = text[:PREVIEW_CHARS] + f"\n… ({len(text) - PREVIEW_CHARS:,} more characters)"
    return text


def trace(watch: Watch, http, session: Session | None = None) -> dict:
    with location.using(location.load(session) if session is not None else None):
        return trace_stages(watch, http, session)


def trace_stages(watch: Watch, http, session: Session | None = None) -> dict:
    """A dry run that keeps what each stage produced, for the dashboard's "Try it":

        {"source": text | None, "records": [...], "checks": [{record, matched, reason, seen}],
         "status": "ok" | "no_data" | "error", "stage": where it stopped, "error": message}

    Like dry_run it stores nothing and runs no actions. With a session, each matching record
    says whether it's already an event ("seen"), i.e. whether a real run would act on it."""
    result = {"source": None, "records": [], "checks": [], "status": "ok", "stage": None,
              "error": ""}  # fmt: skip
    stage = "source"
    try:
        check_country(watch)
        data = fetch(watch, http)
        result["source"] = preview(data)
        stage = "extract"
        result["records"] = extract(watch, data)
        stage = "condition"
        for record in result["records"]:
            matched, reason = evaluate(watch, record)
            seen = None
            if matched and session is not None:
                key = event_key(watch.name, record, watch.key)
                seen = session.scalar(select(Event.id).where(Event.key == key)) is not None
            result["checks"].append(
                {"record": record, "matched": matched, "reason": reason, "seen": seen}
            )
    except (NoData, Skipped) as exc:  # a skipped watch shows as "not now", with the reason
        result.update(status="no_data", stage=stage, error=str(exc))
    except Exception as exc:
        result.update(status="error", stage=stage, error=f"{type(exc).__name__}: {exc}")
    return result
