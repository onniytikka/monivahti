"""Action plugins: what happens when a new record meets its condition.

An action gets the watch, the record, the condition's reason, its own params from the watch
file, and the HTTP client. If an action raises, the runner doesn't store that record's event,
so the next run tries it again (at-least-once delivery); other records are unaffected.
"""

import json
import os
import time

from monivahti.plugins import plugin

TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_MAX_CHARS = 4096  # Telegram's limit for one message
TELEGRAM_TRIES = 3
sleep = time.sleep  # replaced in tests, so they don't wait


@plugin("action", "log")
def log(watch, record: dict, reason: str, params: dict, http=None) -> None:
    """Print one line: the watch's name, why it matched, and the record."""
    print(f"[{watch.name}] {reason}: {json.dumps(record, ensure_ascii=False, sort_keys=True)}")


class TelegramError(RuntimeError):
    """A send failed. The message never contains the bot token: errors end up in the database and
    on the dashboard, and the token sits in the URL, which requests puts in its own errors."""


def telegram_text(watch, record: dict, reason: str) -> str:
    """Plain text, not Markdown or HTML: record values come from the outside world, and with a
    parse mode a stray * or < would make Telegram reject the message (or format it)."""
    lines = [f"🔔 {watch.name}", reason, ""]
    # "id" is for telling events apart, not for reading ("GUID50474378").
    lines += [
        f"{key}: {value}"
        for key, value in record.items()
        if value not in (None, "") and key != "id"
    ]
    text = "\n".join(lines)
    if len(text) > TELEGRAM_MAX_CHARS:
        text = text[: TELEGRAM_MAX_CHARS - 1] + "…"
    return text


def telegram_call(http, method: str, payload: dict, token: str) -> dict:
    """One Bot API call, retried when Telegram says to slow down (429, with retry_after)."""
    for attempt in range(1, TELEGRAM_TRIES + 1):
        try:
            response = http.post(f"{TELEGRAM_API}/bot{token}/{method}", json=payload, timeout=20)
            body = response.json()
        except Exception as exc:
            # Only the exception's type: its text may include the URL, and with it the token.
            raise TelegramError(f"{method}: {type(exc).__name__} talking to Telegram") from None
        if body.get("ok"):
            return body
        retry_after = (body.get("parameters") or {}).get("retry_after")
        if body.get("error_code") == 429 and retry_after and attempt < TELEGRAM_TRIES:
            sleep(min(int(retry_after), 30))
            continue
        raise TelegramError(
            f"{method}: Telegram said {body.get('error_code')}: {body.get('description')}"
        )
    raise AssertionError("unreachable")


def telegram_token() -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not set")
    return token


@plugin("action", "telegram")
def telegram(watch, record: dict, reason: str, params: dict, http=None) -> None:
    """Send the match to a Telegram chat through your bot.

    The token is read from TELEGRAM_BOT_TOKEN, never from the watch file (watch files are
    committed and shown on the dashboard). The chat is `chat_id` in the action, or
    TELEGRAM_CHAT_ID; `python -m monivahti telegram-setup` finds yours."""
    chat_id = params.get("chat_id") or os.environ.get("TELEGRAM_CHAT_ID")
    if not chat_id:
        raise TelegramError("no chat: set TELEGRAM_CHAT_ID or chat_id in the action")
    payload = {
        "chat_id": chat_id,
        "text": telegram_text(watch, record, reason),
        "link_preview_options": {"is_disabled": True},
    }
    telegram_call(http, "sendMessage", payload, telegram_token())


def validate_telegram(params: dict) -> None:
    if {"token", "bot_token"} & set(params):
        raise ValueError("telegram: put the token in TELEGRAM_BOT_TOKEN, not in the watch")
    unknown = set(params) - {"type", "chat_id"}
    if unknown:
        raise ValueError(f"telegram: unknown setting(s) {', '.join(sorted(unknown))}")


telegram.validate = validate_telegram
