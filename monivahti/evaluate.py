"""Measure the LLM extractor on cases with known answers:

    python -m monivahti.evaluate evals/events.toml

The file has one `extract` table (as in a watch) and [[case]] tables, each with `text` and the
`expected` record. The report shows, per field, how many cases the model got right, and which
cases failed. Run it after changing instructions, fields or the model: it turns "seems to
work" into a number. It calls the real model, so it needs GOOGLE_API_KEY; tests use a fake.
"""

import argparse
import sys
import tomllib
from pathlib import Path

from monivahti.llm import llm, validate


def same(expected, actual) -> bool:
    """Numbers within 0.005; text case- and whitespace-insensitive, and one may contain the other
    ("Jazz Night" matches "Jazz Night with the Tuomi Trio"); anything else must be equal."""
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return abs(expected - actual) < 0.005
    if isinstance(expected, str) and isinstance(actual, str):
        e, a = " ".join(expected.casefold().split()), " ".join(actual.casefold().split())
        return e == a or (bool(e) and bool(a) and (e in a or a in e))
    return expected == actual


def evaluate(path: Path, extract=llm) -> dict:
    with open(path, "rb") as f:
        spec = tomllib.load(f)
    params = spec["extract"]
    validate(params)
    fields = {name: [0, 0] for name in params["fields"]}  # name -> [right, total]
    failures = []
    for case in spec["case"]:
        # TOML has no null, so the cases file writes "__null__" for "the field should be null".
        case["expected"] = {k: None if v == "__null__" else v for k, v in case["expected"].items()}
        try:
            (got,) = extract({"title": case.get("title", ""), "text": case["text"]}, params)
        except Exception as exc:  # a case the model can't answer at all counts as all wrong
            got, error = {}, f"{type(exc).__name__}: {exc}"
        else:
            error = ""
        wrong = []
        for name in fields:
            fields[name][1] += 1
            if not error and same(case["expected"].get(name), got.get(name)):
                fields[name][0] += 1
            else:
                wrong.append(
                    f"{name}: expected {case['expected'].get(name)!r}, got {got.get(name)!r}"
                )
        if wrong or error:
            failures.append((case["name"], error or "; ".join(wrong)))
    right = sum(r for r, _ in fields.values())
    total = sum(t for _, t in fields.values())
    return {"fields": fields, "failures": failures, "score": right / total if total else 0.0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="monivahti.evaluate", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("cases", type=Path)
    args = parser.parse_args(argv)
    report = evaluate(args.cases)
    for name, (right, total) in report["fields"].items():
        print(f"{name:<16} {right}/{total}")
    for case, why in report["failures"]:
        print(f"  ✗ {case}: {why}")
    print(f"overall: {report['score']:.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
