import re

import pytest

from monivahti.conditions import always, compare
from monivahti.extractors import ExtractError, fields, follow

DATA = {"data": [{"price": 2.5, "start": "2026-12-01T22:00Z"}, {"price": 4.0}], "meta": {"n": 2}}


def test_follow_walks_dicts_and_lists():
    assert follow(DATA, "data.0.price") == 2.5
    assert follow(DATA, "data.-1.price") == 4.0
    assert follow(DATA, "meta.n") == 2


@pytest.mark.parametrize(
    "path, message",
    [
        ("missing", "no key 'missing'"),
        ("data.5.price", "index 5 out of range (2 items)"),
        ("data.first", "expected a list index, got 'first'"),
        ("meta.n.x", "can't look up 'x' in a int"),
    ],
)
def test_follow_explains_what_is_wrong(path, message):
    with pytest.raises(ExtractError, match=re.escape(message)):
        follow(DATA, path)


def test_fields_builds_a_flat_record():
    params = {"fields": {"now": "data.0.price", "count": "meta.n"}}
    assert fields(DATA, params) == [{"now": 2.5, "count": 2}]


def test_fields_each_makes_one_record_per_item():
    params = {"each": "data", "fields": {"price": "price"}, "max_items": 5}
    assert fields(DATA, params) == [{"price": 2.5}, {"price": 4.0}]
    with pytest.raises(ExtractError, match="expected a list, got dict"):
        fields(DATA, {"each": "meta", "fields": {}})


def test_always_matches():
    assert always({}, {}) == (True, "changed")


@pytest.mark.parametrize(
    "op, value, expected",
    [("<", 3, True), ("<", 2, False), ("<=", 2.5, True), (">", 2, True), (">=", 3, False),
     ("==", 2.5, True), ("!=", 2.5, False)],
)  # fmt: skip
def test_compare_ops(op, value, expected):
    matched, reason = compare({"price": 2.5}, {"field": "price", "op": op, "value": value})
    assert matched is expected
    assert reason == (f"price 2.5 {op} {value}" if expected else f"not price 2.5 {op} {value}")


def test_compare_missing_or_null_field_never_matches():
    params = {"field": "price", "op": "<", "value": 3}
    assert compare({}, params) == (False, "price is missing")
    assert compare({"price": None}, params) == (False, "price is missing")


def test_compare_mismatched_types_do_not_crash():
    matched, reason = compare({"price": "2.5"}, {"field": "price", "op": "<", "value": 3})
    assert not matched and "can't be compared" in reason


def test_compare_rejects_unknown_op():
    with pytest.raises(ValueError, match="unknown op '=>'"):
        compare({"price": 1}, {"field": "price", "op": "=>", "value": 3})
