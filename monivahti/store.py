"""What the runner remembers: every run, and every event (a new record that met its condition).

SQLAlchemy keeps this portable: SQLite on a laptop and in tests, PostgreSQL when deployed,
chosen by the database URL.
"""

import hashlib
import json
from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class Run(Base):
    """One check of one watch, whatever happened."""

    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    watch: Mapped[str] = mapped_column(String(100), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(20)
    )  # new, seen, no_match, unchanged, no_data, error
    detail: Mapped[str] = mapped_column(Text, default="")
    # Fingerprint of what the source returned; None when the run failed.
    source_hash: Mapped[str | None] = mapped_column(String(64), default=None)


class Event(Base):
    """A record that met its watch's condition, stored once: its key is unique."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    watch: Mapped[str] = mapped_column(String(100), index=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    record: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SavedWatch(Base):
    """A watch created in the dashboard, kept as the TOML text the user wrote, so it reads back
    exactly as typed (comments included). It is parsed and checked again whenever it's used."""

    __tablename__ = "watches"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    toml: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class State(Base):
    """Small named values the runner keeps between runs, such as where the user is now
    (`location`) and how far the bot's messages have been read (`telegram_offset`)."""

    __tablename__ = "state"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def event_key(watch_name: str, record: dict, fields: tuple[str, ...] = ()) -> str:
    """The same record from the same watch always gives the same key: SHA-256 of a canonical
    JSON form (sorted keys), so field order in the source doesn't matter.

    With `fields` (a watch's `key`), only those fields count: a forecast's "rain on Friday"
    is the same event when the predicted millimetres change between runs."""
    if fields:
        record = {name: record.get(name) for name in fields}
    canonical = json.dumps([watch_name, record], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def database_url(url: str) -> str:
    """Hosted PostgreSQL (Neon, Azure) hands out postgresql://... URLs, which SQLAlchemy would
    open with psycopg2; this project uses psycopg 3, so say so in the URL."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def connect(url: str, **engine_kwargs) -> sessionmaker:
    """Create the tables if needed and return a session factory.

    pool_pre_ping checks a pooled connection before using it. The dashboard keeps a pool
    between requests, and a hosted database can drop idle connections (a serverless one like
    Neon suspends; Azure restarts for maintenance); without the check, the first request
    after that would fail."""
    url = database_url(url)
    if not url.startswith("sqlite"):
        engine_kwargs.setdefault("pool_pre_ping", True)
    engine = create_engine(url, **engine_kwargs)
    Base.metadata.create_all(engine)
    return sessionmaker(engine)
