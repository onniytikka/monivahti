"""Action plugins: what happens when a new record meets its condition.

An action gets the watch, the record and the condition's reason. Step 1 only prints; the
Telegram action comes in a later step. If an action raises, the runner doesn't store the
event, so the next run tries again (at-least-once delivery).
"""

import json

from monivahti.plugins import plugin


@plugin("action", "log")
def log(watch, record: dict, reason: str, params: dict) -> None:
    """Print one line: the watch's name, why it matched, and the record."""
    print(f"[{watch.name}] {reason}: {json.dumps(record, ensure_ascii=False, sort_keys=True)}")
