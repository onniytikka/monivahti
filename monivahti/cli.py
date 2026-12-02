"""Command line:

    python -m monivahti run [watches.toml] [--dry-run] [--db URL]
    python -m monivahti serve [--db URL] [--port 8000]
    python -m monivahti telegram-setup

`run` checks the watches in the file, or, without a file, the watches saved from the dashboard.
A scheduler (cron locally, an Azure Container Apps job later) runs it every few minutes; the
exit status is 1 if any watch failed, so the scheduler's logs show it. `serve` starts the
dashboard and its API. `telegram-setup` finds the chat your bot should write to.
"""

import argparse
import json
import os
from pathlib import Path

import requests

from monivahti.config import ConfigError, load_saved_watches, load_watches
from monivahti.runner import dry_run, run_all
from monivahti.store import connect

USER_AGENT = "monivahti/0.1 (+https://github.com/onniytikka/monivahti)"


def main(argv: list[str] | None = None, http=None) -> int:
    parser = argparse.ArgumentParser(prog="monivahti", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="check every watch once")
    run.add_argument(
        "config", type=Path, nargs="?", help="a watches file (TOML); default: the saved watches"
    )
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="show what each watch sees now; store nothing, run no actions",
    )
    serve = commands.add_parser("serve", help="start the dashboard and its API")
    serve.add_argument(
        "--host",
        default=os.environ.get("MONIVAHTI_HOST", "127.0.0.1"),
        help="default: $MONIVAHTI_HOST or 127.0.0.1 (this computer only)",
    )
    serve.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    commands.add_parser(
        "telegram-setup", help="find your chat ID (message your bot first) and send a test"
    )
    for command in (run, serve):
        command.add_argument(
            "--db",
            default=os.environ.get("DATABASE_URL", "sqlite:///monivahti.db"),
            help="database URL (default: $DATABASE_URL or ./monivahti.db)",
        )
    args = parser.parse_args(argv)

    if http is None:
        http = requests.Session()
        http.headers["User-Agent"] = USER_AGENT  # polite, and some APIs (GitHub) require one
    if args.command == "telegram-setup":
        return telegram_setup(http)
    sessions = connect(args.db)
    if args.command == "serve":
        return serve_dashboard(sessions, http, args.host, args.port)

    try:
        if args.config is not None:
            watches = load_watches(args.config)
        else:
            with sessions() as session:
                watches = load_saved_watches(session)
    except (OSError, ConfigError) as exc:
        parser.exit(2, f"monivahti: {exc}\n")

    if not watches:
        print("monivahti: no watches (none saved from the dashboard, and no file given)")
        return 0
    if args.dry_run:
        outcomes = [o for w in watches for o in dry_run(w, http)]
    else:
        with sessions() as session:
            follow_location(session, http)
            outcomes = run_all(watches, session, http)
    for o in outcomes:
        record = (
            f" {json.dumps(o.record, ensure_ascii=False, sort_keys=True)}"
            if o.record is not None
            else ""
        )
        print(f"{o.watch}: {o.status} ({o.reason}){record}")
    return 1 if any(o.status == "error" for o in outcomes) else 0


def serve_dashboard(sessions, http, host: str, port: int) -> int:
    import uvicorn  # imported here, so `run` (the scheduled job) doesn't load the web server

    from monivahti.api import WEB_DIST, create_app, token_from_env

    token = token_from_env()
    if host not in ("127.0.0.1", "localhost") and not token:
        print("monivahti: refusing to listen beyond this computer without MONIVAHTI_TOKEN")
        return 2
    if not WEB_DIST.is_dir():
        print("monivahti: no built dashboard yet (cd web && npm ci && npm run build); API only")
    uvicorn.run(create_app(sessions, http, token=token), host=host, port=port)
    return 0


def telegram_setup(http) -> int:
    """List the chats that have messaged the bot; with exactly one, send it a test message."""
    from monivahti.actions import TelegramError, telegram_call, telegram_token

    try:
        token = telegram_token()
        updates = telegram_call(http, "getUpdates", {}, token)["result"]
    except TelegramError as exc:
        print(f"monivahti: {exc}")
        return 1
    chats = {}
    for update in updates:
        message = update.get("message") or update.get("channel_post") or {}
        chat = message.get("chat")
        if chat:
            chats[chat["id"]] = chat.get("title") or chat.get("first_name") or chat.get("type")
    if not chats:
        print("No messages yet: open your bot in Telegram, send it any message, run this again.")
        return 1
    for chat_id, name in chats.items():
        print(f"{chat_id}\t{name}")
    if len(chats) > 1:
        print("Several chats: set TELEGRAM_CHAT_ID to the one Monivahti should use.")
        return 0
    (chat_id,) = chats
    try:
        telegram_call(http, "sendMessage", {"chat_id": chat_id, "text": "Monivahti is connected."},
                      token)  # fmt: skip
    except TelegramError as exc:
        print(f"monivahti: {exc}")
        return 1
    print(f"Sent a test message. Now set TELEGRAM_CHAT_ID={chat_id}")
    return 0


def follow_location(session, http) -> None:
    """Before the watches: pick up a location the user shared with the bot. Only with Telegram
    set up, and never fatal: the watches run with the last known location if this fails."""
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return
    from monivahti.location import refresh_from_telegram

    try:
        print(refresh_from_telegram(session, http))
    except Exception as exc:
        session.rollback()
        print(f"location: not updated ({type(exc).__name__}: {exc})")
