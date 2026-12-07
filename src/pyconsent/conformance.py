"""Load the shared conformance vectors and run them against an evaluator.

Ports of the evaluator (Rust in PyTagShield, PyCustomerHub, PyReverseETL)
copy ``vectors/evaluate.v1.json`` and check the same cases.
"""

from __future__ import annotations

import json
from datetime import timedelta
from importlib import resources
from typing import Any

from .evaluate import Destination, Policy, evaluate
from .record import parse_time


def load_vectors() -> dict[str, Any]:
    text = resources.files("pyconsent").joinpath("vectors/evaluate.v1.json").read_text()
    return json.loads(text)


def policy_from_vector(raw: dict[str, Any]) -> Policy:
    age = raw.get("max_record_age_seconds")
    return Policy(
        destinations={
            name: Destination(name, spec.get("vendor"), frozenset(spec.get("purposes", [])))
            for name, spec in raw["destinations"].items()
        },
        require_vendor_consent=raw["require_vendor_consent"],
        minimize_for=frozenset(raw["minimize_for"]),
        current_policy_version=raw.get("current_policy_version"),
        max_record_age=timedelta(seconds=age) if age is not None else None,
    )


def run_vectors() -> list[tuple[str, str, str]]:
    """Return ``(case, expected, actual)`` for every case that disagrees."""
    vectors = load_vectors()
    now = parse_time(vectors["now"], "now")
    failures = []
    for case in vectors["cases"]:
        fetched = case.get("fetched_at")
        decision = evaluate(
            case["record"],
            case["purpose"],
            case["destination"],
            policy=policy_from_vector(case["policy"]),
            now=now,
            fetched_at=parse_time(fetched, "fetched_at") if fetched else None,
            latest_known_revision=case.get("latest_known_revision"),
        )
        expected = f"{case['expect']['outcome']}/{case['expect']['reason']}"
        actual = f"{decision.outcome}/{decision.reason}"
        if expected != actual:
            failures.append((case["name"], expected, actual))
    return failures
