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

from monivahti import builtin_plugins  # noqa: F401  (fills the registry used below)
from monivahti.plugins import get


@dataclass(frozen=True)
class Watch:
    name: str
    source: dict
    extract: dict
    condition: dict
    actions: tuple[dict, ...] = ()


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
            get("action", action.get("type", ""))
        except ValueError as exc:
            raise ConfigError(f"{name}: {exc}") from None
    return Watch(name=name, actions=actions, **stages)


def load_watches(path: Path) -> list[Watch]:
    with open(path, "rb") as f:  # tomllib reads bytes, so the file's encoding is always UTF-8
        data = tomllib.load(f)
    watches = [parse_watch(raw, i) for i, raw in enumerate(data.get("watch", []))]
    names = [w.name for w in watches]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ConfigError(f"watch names must be unique: {', '.join(duplicates)}")
    return watches
