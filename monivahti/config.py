"""Watches are written in a TOML file, one [[watch]] table each:

    [[watch]]
    name = "flask-release"
    source = { type = "http_json", url = "https://api.github.com/repos/pallets/flask/releases" }
    extract = { type = "fields", fields = { tag = "0.tag_name" } }
    condition = { type = "always" }
    actions = [{ type = "log" }]

Loading checks every plugin name up front, so a typo fails at start-up, not at 3 a.m.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from monivahti import builtin_plugins  # noqa: F401  (fills the registry used below)
from monivahti.plugins import get
from monivahti.store import SavedWatch


@dataclass(frozen=True)
class Watch:
    name: str
    source: dict
    extract: dict
    condition: dict
    actions: tuple[dict, ...] = ()
    # On the first run, store what matches without acting: a new feed watch shouldn't send
    # twenty messages about old posts. Off by default ("cheap hours tomorrow" should alert).
    quiet_start: bool = False
    # The record fields that identify an event; all of them if empty. Needed when a record
    # carries values that change between runs (a forecast's amounts) but means the same thing.
    key: tuple[str, ...] = ()
    # Run only while the user's shared location is in one of these countries (ISO codes, "FI").
    countries: tuple[str, ...] = ()


class ConfigError(ValueError):
    """The watches file is invalid; the message says which watch and why."""


def parse_watch(raw: dict, index: int) -> Watch:
    name = raw.get("name")
    if not name:
        raise ConfigError(f"watch #{index + 1} has no name")
    stages = {"source": raw.get("source"), "extract": raw.get("extract"),
              "condition": raw.get("condition", {"type": "always"})}  # fmt: skip
    for stage, params in stages.items():
        if not isinstance(params, dict) or "type" not in params:
            raise ConfigError(f"{name}: {stage} needs a table with a type")
        try:
            fn = get(stage, params["type"])
            if hasattr(fn, "validate"):  # a plugin may check its own params up front
                fn.validate(params)
        except (ValueError, KeyError) as exc:
            raise ConfigError(f"{name}: {stage}: {exc}") from None
    actions = tuple(raw.get("actions", []))
    for action in actions:
        try:
            fn = get("action", action.get("type", ""))
            if hasattr(fn, "validate"):
                fn.validate(action)
        except ValueError as exc:
            raise ConfigError(f"{name}: {exc}") from None
    quiet_start = raw.get("quiet_start", False)
    if not isinstance(quiet_start, bool):
        raise ConfigError(f"{name}: quiet_start must be true or false")
    key = raw.get("key", [])
    if not isinstance(key, list) or not all(isinstance(k, str) and k for k in key):
        raise ConfigError(f"{name}: key must be a list of field names")
    countries = raw.get("countries", [])
    if not isinstance(countries, list) or not all(
        isinstance(c, str) and len(c) == 2 for c in countries
    ):
        raise ConfigError(f'{name}: countries must be a list of two-letter codes, e.g. ["FI"]')
    return Watch(
        name=name,
        actions=actions,
        quiet_start=quiet_start,
        key=tuple(key),
        countries=tuple(c.upper() for c in countries),
        **stages,
    )


def load_watches(path: Path) -> list[Watch]:
    with open(path, "rb") as f:  # tomllib reads bytes, so the file's encoding is always UTF-8
        data = tomllib.load(f)
    return unique([parse_watch(raw, i) for i, raw in enumerate(data.get("watch", []))])


def parse_watch_text(text: str) -> Watch:
    """One watch written in the dashboard: the keys of a [[watch]] table, without the header."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"not valid TOML: {exc}") from None
    return parse_watch(raw, 0)


def load_saved_watches(session) -> list[Watch]:
    """The watches saved from the dashboard. One that no longer loads (a plugin was removed, say)
    stops the run, like a bad watches file: better a loud failure than a silently skipped watch."""
    saved = session.scalars(select(SavedWatch).order_by(SavedWatch.name))
    return unique([parse_watch_text(s.toml) for s in saved])


def unique(watches: list[Watch]) -> list[Watch]:
    names = [w.name for w in watches]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ConfigError(f"watch names must be unique: {', '.join(duplicates)}")
    return watches
