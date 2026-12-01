"""Command line: `python -m monivahti run watches.toml [--dry-run] [--db URL]`.

A scheduler (cron locally, an Azure Container Apps job later) runs this every few minutes.
The exit status is 1 if any watch failed, so the scheduler's logs show it.
"""

import argparse
import json
import os
from pathlib import Path

import requests

from monivahti.config import ConfigError, load_watches
from monivahti.runner import dry_run, run_all
from monivahti.store import connect

USER_AGENT = "monivahti/0.1 (+https://github.com/onniytikka/monivahti)"


def main(argv: list[str] | None = None, http=None) -> int:
    parser = argparse.ArgumentParser(prog="monivahti", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="check every watch once")
    run.add_argument("config", type=Path, help="the watches file (TOML)")
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="show what each watch sees now; store nothing, run no actions",
    )
    run.add_argument(
        "--db",
        default=os.environ.get("DATABASE_URL", "sqlite:///monivahti.db"),
        help="database URL (default: $DATABASE_URL or ./monivahti.db)",
    )
    args = parser.parse_args(argv)

    try:
        watches = load_watches(args.config)
    except (OSError, ConfigError) as exc:
        parser.exit(2, f"monivahti: {exc}\n")
    if http is None:
        http = requests.Session()
        http.headers["User-Agent"] = USER_AGENT  # polite, and some APIs (GitHub) require one

    if args.dry_run:
        outcomes = [o for w in watches for o in dry_run(w, http)]
    else:
        with connect(args.db)() as session:
            outcomes = run_all(watches, session, http)
    for o in outcomes:
        record = (
            f" {json.dumps(o.record, ensure_ascii=False, sort_keys=True)}"
            if o.record is not None
            else ""
        )
        print(f"{o.watch}: {o.status} ({o.reason}){record}")
    return 1 if any(o.status == "error" for o in outcomes) else 0
