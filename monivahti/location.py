"""Where the user is now, so one watch can follow them: weather in Marbella this week, in Espoo
the next.

The user shares their location with the Telegram bot (📎 → Location, once or live). Each run
reads the bot's new messages first and keeps only the latest location: no history. Watches then
use {lat}, {lon}, {place} and {country} in their source's URL or query, like {today}.

Coordinates are rounded to two decimals (about 1 km): plenty for weather and traffic, less
exact than the phone, and stable between small moves, so the source's URL stays the same.
"""

import contextvars
import math
import os
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from monivahti.store import State

PLACEHOLDERS = ("{lat}", "{lon}", "{place}", "{country}")
NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
MOVED_KM = 2  # look the place name up again only after moving this far

_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("location", default=None)


class NoLocation(Exception):
    """A watch uses the location, and none has been shared yet."""


def load(session: Session) -> dict | None:
    state = session.get(State, "location")
    return None if state is None else state.value


def save(session: Session, key: str, value: dict) -> None:
    state = session.get(State, key)
    if state is None:
        state = State(key=key)
        session.add(state)
    state.value, state.updated_at = value, datetime.now(UTC)


@contextmanager
def using(location: dict | None):
    """Make `location` the one placeholders are filled from, for the code inside the block.
    A context variable, not a global: the dashboard serves requests in parallel threads."""
    token = _current.set(location)
    try:
        yield
    finally:
        _current.reset(token)


def current() -> dict | None:
    return _current.get()


def fill(value):
    """Replace the location placeholders in a string; other values pass through."""
    if not isinstance(value, str) or not any(p in value for p in PLACEHOLDERS):
        return value
    here = current()
    if here is None:
        raise NoLocation("no location yet: share your location with the Telegram bot")
    for name in ("lat", "lon", "place", "country"):
        value = value.replace("{" + name + "}", str(here.get(name, "")))
    return value


def distance_km(a: dict, b: dict) -> float:
    """Great-circle distance (haversine): good to a few metres at these scales."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def place_name(lat: float, lon: float, http) -> tuple[str, str]:
    """("Marbella", "ES") from OpenStreetMap's Nominatim, at city level. Its usage policy asks
    for at most one request a second and an identifying User-Agent; this makes one per move."""
    response = http.get(
        NOMINATIM,
        params={"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 10},
        timeout=10,
    )
    response.raise_for_status()
    address = response.json().get("address", {})
    name = next(
        (address[k] for k in ("city", "town", "village", "municipality", "county") if k in address),
        f"{lat}, {lon}",
    )
    return name, address.get("country_code", "").upper()


def refresh_from_telegram(session: Session, http) -> str:
    """Read the bot's new messages and keep the latest shared location from the user's chat.
    Returns a line for the run's log. Messages from any other chat are ignored: anyone can
    find a bot and send it a location, and only the owner may move the watches.

    Live locations arrive as edits of the original message, so edits are read too."""
    from monivahti.actions import telegram_call, telegram_token

    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    token = telegram_token()
    offset_state = session.get(State, "telegram_offset")
    offset = offset_state.value["next"] if offset_state else 0
    updates = telegram_call(
        http,
        "getUpdates",
        {"offset": offset, "timeout": 0, "allowed_updates": ["message", "edited_message"]},
        token,
    )["result"]
    shared = None
    for update in updates:
        message = update.get("message") or update.get("edited_message") or {}
        if str(message.get("chat", {}).get("id")) == chat_id and "location" in message:
            shared = message["location"]
    if updates:
        # Telegram forgets updates up to `offset`: the next run gets only newer ones.
        save(session, "telegram_offset", {"next": updates[-1]["update_id"] + 1})
    if shared is None:
        session.commit()
        return "location: no new location shared"

    new = {"lat": round(shared["latitude"], 2), "lon": round(shared["longitude"], 2)}
    old = load(session)
    if old and old.get("place") and distance_km(old, new) < MOVED_KM:
        new.update(place=old["place"], country=old["country"])
        changed = False
    else:
        try:
            new["place"], new["country"] = place_name(new["lat"], new["lon"], http)
        except Exception as exc:  # no name is better than no location
            new["place"], new["country"] = f"{new['lat']}, {new['lon']}", ""
            print(f"location: no place name ({type(exc).__name__})")
        changed = not old or old.get("place") != new["place"]
    save(session, "location", new)
    session.commit()
    if changed:
        where = f"{new['place']}, {new['country']}" if new["country"] else new["place"]
        telegram_call(
            http, "sendMessage", {"chat_id": chat_id, "text": f"📍 Following you in {where}."},
            token,
        )  # fmt: skip
        return f"location: now {where}"
    return f"location: still {new['place']}"
