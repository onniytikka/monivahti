"""Command line:

    python -m monivahti run [watches.toml] [--dry-run] [--db URL]
    python -m monivahti serve [--db URL] [--port 8000]

`run` checks the watches in the file, or, without a file, the watches saved from the dashboard.
A scheduler (cron locally, an Azure Container Apps job later) runs it every few minutes; the
exit status is 1 if any watch failed, so the scheduler's logs show it. `serve` starts the
dashboard and its API.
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
    serve.add_argument("--host", default="127.0.0.1", help="default: this computer only")
    serve.add_argument("--port", type=int, default=8000)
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

    if args.dry_run:
        outcomes = [o for w in watches for o in dry_run(w, http)]
    else:
        with sessions() as session:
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
