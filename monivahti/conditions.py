"""Condition plugins: decide whether a record matters, and say why.

Each returns (matched, reason). The reason is stored with the event and shown in
notifications, so it should read well on its own, e.g. "price 2.1 < 3".
"""

import operator

from monivahti.plugins import plugin

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}  # fmt: skip


@plugin("condition", "always")
def always(record: dict, params: dict) -> tuple[bool, str]:
    """Every record matters. With the runner's de-duplication: "tell me when it changes"."""
    return True, "changed"


@plugin("condition", "compare")
def compare(record: dict, params: dict) -> tuple[bool, str]:
    """Params: field, op (one of < <= > >= == !=), value. A missing or null field never matches."""
    field, op, value = params["field"], params["op"], params["value"]
    if op not in OPS:
        raise ValueError(f"unknown op {op!r}; use one of {' '.join(OPS)}")
    actual = record.get(field)
    if actual is None:
        return False, f"{field} is missing"
    try:
        matched = OPS[op](actual, value)
    except TypeError:  # e.g. comparing the text "3.5" with the number 3
        return False, f"{field} {actual!r} can't be compared with {value!r}"
    return (
        matched,
        f"{field} {actual} {op} {value}" if matched else f"not {field} {actual} {op} {value}",
    )
