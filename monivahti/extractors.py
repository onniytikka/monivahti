"""Extract plugins: turn raw source data into a small flat record.

The record is what conditions test, what gets stored, and what decides whether two runs saw
"the same thing", so it should hold only the fields that matter.
"""

from typing import Any

from monivahti.plugins import plugin


class ExtractError(ValueError):
    """The data doesn't have the shape the watch expects."""


def follow(data: Any, path: str) -> Any:
    """Follow a dotted path: "items.0.price" means data["items"][0]["price"]."""
    current = data
    for part in path.split("."):
        if isinstance(current, list):
            if not part.lstrip("-").isdigit():
                raise ExtractError(f"{path!r}: expected a list index, got {part!r}")
            index = int(part)
            if not -len(current) <= index < len(current):
                raise ExtractError(f"{path!r}: index {index} out of range ({len(current)} items)")
            current = current[index]
        elif isinstance(current, dict):
            if part not in current:
                raise ExtractError(f"{path!r}: no key {part!r}")
            current = current[part]
        else:
            raise ExtractError(f"{path!r}: can't look up {part!r} in a {type(current).__name__}")
    return current


def items_of(data: Any, params: dict) -> list:
    """With `each = "path"`, the list at that path (at most max_items); each item becomes one
    record. Without it, the whole data is one item."""
    if "each" not in params:
        return [data]
    items = follow(data, params["each"])
    if not isinstance(items, list):
        raise ExtractError(f"each {params['each']!r}: expected a list, got {type(items).__name__}")
    return items[: params.get("max_items", 20)]


@plugin("extract", "fields")
def fields(data: Any, params: dict) -> list[dict]:
    """Params: fields = {record name: dotted path}, every path must exist; optional each.
    Returns a list of records, one per item."""
    return [{name: follow(item, path) for name, path in params["fields"].items()}
            for item in items_of(data, params)]  # fmt: skip
