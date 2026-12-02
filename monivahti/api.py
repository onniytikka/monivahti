"""The dashboard's API (FastAPI), and the built dashboard itself.

    python -m monivahti serve            # http://127.0.0.1:8000

Endpoints, all JSON under /api:

    GET    /api/watches                 saved watches, each with its last run and event count
    GET    /api/watches/{name}          one saved watch, with its TOML
    POST   /api/watches                 save {"toml": "...", "replaces": name of the one edited}
    DELETE /api/watches/{name}          forget the watch; its runs and events stay
    POST   /api/try                     {"toml": "..."} -> what each stage produces right now
    GET    /api/runs?watch=&limit=      newest first
    GET    /api/events?watch=&limit=    newest first
    GET    /api/location                where watches with {lat}/{lon} look now (or null)

"Try" fetches whatever URL the watch names and may call the LLM, so anyone who can reach the API
can make the server fetch things and spend the model quota. Locally it listens on 127.0.0.1
only. Set MONIVAHTI_TOKEN and every /api call needs "Authorization: Bearer <token>"; the
dashboard asks for the token once and keeps it in the browser.
"""

import hmac
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from monivahti.config import ConfigError, parse_watch_text
from monivahti.runner import trace
from monivahti.store import Event, Run, SavedWatch, State

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


class WatchText(BaseModel):
    toml: str


class SaveWatch(WatchText):
    replaces: str | None = None  # the saved watch being edited; None for a new one


def create_app(
    sessions: sessionmaker,
    http,
    token: str | None = None,
    static_dir: Path | None = WEB_DIST,
) -> FastAPI:
    """The app, given its database and HTTP client, so tests pass an in-memory database and a
    fake client: the same seams as the runner."""
    app = FastAPI(title="Monivahti", docs_url="/api/docs", openapi_url="/api/openapi.json")

    def db():
        with sessions() as session:
            yield session

    # Annotated dependencies: a route that takes `session: DB` gets a session that is closed
    # when the request ends.
    DB = Annotated[Session, Depends(db)]
    Limit = Annotated[int, Query(ge=1, le=500)]

    def check_token(authorization: Annotated[str, Header()] = ""):
        # compare_digest takes the same time however much of the token matches, so response
        # times can't be used to guess it a character at a time.
        if token and not hmac.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(401, "missing or wrong token")

    def parse(text: str):
        try:
            return parse_watch_text(text)
        except ConfigError as exc:
            raise HTTPException(400, str(exc)) from None

    def summary(saved: SavedWatch, session: Session) -> dict:
        last = session.scalars(
            select(Run).where(Run.watch == saved.name).order_by(Run.id.desc()).limit(1)
        ).first()
        events = session.scalar(select(func.count(Event.id)).where(Event.watch == saved.name))
        return {
            "name": saved.name,
            "toml": saved.toml,
            "updated_at": utc(saved.updated_at),
            "events": events,
            "last_run": None if last is None else run_json(last),
        }

    def find(name: str, session: Session) -> SavedWatch:
        saved = session.scalar(select(SavedWatch).where(SavedWatch.name == name))
        if saved is None:
            raise HTTPException(404, f"no saved watch named {name!r}")
        return saved

    guarded = [Depends(check_token)]

    @app.get("/api/watches", dependencies=guarded)
    def list_watches(session: DB):
        saved = session.scalars(select(SavedWatch).order_by(SavedWatch.name))
        return [summary(s, session) for s in saved]

    @app.get("/api/watches/{name}", dependencies=guarded)
    def get_watch(name: str, session: DB):
        return summary(find(name, session), session)

    @app.post("/api/watches", dependencies=guarded)
    def save_watch(body: SaveWatch, session: DB):
        """Create a watch, or with `replaces`, change that one (renaming it if the TOML's name
        differs). Never overwrites a different watch: a new watch whose name is taken is a 409."""
        watch = parse(body.toml)
        saved = find(body.replaces, session) if body.replaces else None
        if saved is None or saved.name != watch.name:
            if session.scalar(select(SavedWatch.id).where(SavedWatch.name == watch.name)):
                raise HTTPException(409, f"a watch named {watch.name!r} already exists")
        if saved is None:
            saved = SavedWatch()
            session.add(saved)
        saved.name, saved.toml, saved.updated_at = watch.name, body.toml, datetime.now(UTC)
        session.commit()
        return summary(saved, session)

    @app.delete("/api/watches/{name}", status_code=204, dependencies=guarded)
    def delete_watch(name: str, session: DB):
        session.delete(find(name, session))
        session.commit()

    @app.post("/api/try", dependencies=guarded)
    def try_watch(body: WatchText, session: DB):
        # A plain def, not async: FastAPI runs it in a thread pool, so a slow source or model
        # call doesn't block other requests.
        return jsonable_encoder(trace(parse(body.toml), http, session))

    @app.get("/api/location", dependencies=guarded)
    def where(session: DB):
        state = session.get(State, "location")
        if state is None:
            return None
        return {**state.value, "updated_at": utc(state.updated_at)}

    @app.get("/api/runs", dependencies=guarded)
    def runs(
        session: DB,
        watch: str | None = None,
        limit: Limit = 50,
    ):
        query = select(Run).order_by(Run.id.desc()).limit(limit)
        if watch:
            query = query.where(Run.watch == watch)
        return [run_json(r) for r in session.scalars(query)]

    @app.get("/api/events", dependencies=guarded)
    def events(
        session: DB,
        watch: str | None = None,
        limit: Limit = 50,
    ):
        query = select(Event).order_by(Event.id.desc()).limit(limit)
        if watch:
            query = query.where(Event.watch == watch)
        return [
            {
                "id": e.id,
                "watch": e.watch,
                "record": e.record,
                "reason": e.reason,
                "created_at": utc(e.created_at),
            }
            for e in session.scalars(query)
        ]

    # The built dashboard (npm run build in web/). Mounted last, so /api routes win.
    if static_dir is not None and static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="dashboard")
    return app


def utc(moment: datetime) -> datetime:
    """Every time the API sends is in UTC. SQLite gives times back without a zone (they were
    stored in UTC, so say so, or the browser would read them as local time); PostgreSQL gives
    them in the database session's zone, which differs between servers."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def run_json(run: Run) -> dict:
    return {"id": run.id, "watch": run.watch, "started_at": utc(run.started_at),
            "status": run.status, "detail": run.detail}  # fmt: skip


def token_from_env() -> str | None:
    return os.environ.get("MONIVAHTI_TOKEN") or None
