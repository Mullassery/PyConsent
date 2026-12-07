"""``pyconsent`` command line.

    pyconsent validate FILE...            validate consent.v1 records / consent-event.v1 events
    pyconsent evaluate RECORD --purpose P [--destination D] [--policy POLICY.json]
    pyconsent vectors [--path]            print the conformance vectors (or their path)

Exit status: 0 valid / permitted, 1 invalid / not permitted, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib import resources

from .conformance import policy_from_vector
from .errors import ConsentValidationError
from .evaluate import Policy, evaluate
from .events import EVENT_SCHEMA, parse_event
from .record import parse_record


def _load(path: str):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pyconsent")
    sub = parser.add_subparsers(dest="command", required=True)
    validate_cmd = sub.add_parser("validate")
    validate_cmd.add_argument("files", nargs="+")
    eval_cmd = sub.add_parser("evaluate")
    eval_cmd.add_argument("record")
    eval_cmd.add_argument("--purpose", required=True)
    eval_cmd.add_argument("--destination")
    eval_cmd.add_argument("--policy", help="policy JSON in the vectors' policy shape")
    vectors_cmd = sub.add_parser("vectors")
    vectors_cmd.add_argument("--path", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "validate":
        failed = 0
        for path in args.files:
            try:
                payload = _load(path)
                if isinstance(payload, dict) and payload.get("schema") == EVENT_SCHEMA:
                    parse_event(payload)
                else:
                    parse_record(payload)
                print(f"ok      {path}")
            except (ConsentValidationError, json.JSONDecodeError, OSError) as error:
                failed += 1
                print(f"invalid {path}: {error}")
        return 1 if failed else 0

    if args.command == "evaluate":
        policy = policy_from_vector(_load(args.policy)) if args.policy else Policy()
        decision = evaluate(_load(args.record), args.purpose, args.destination, policy=policy)
        print(json.dumps(decision.to_dict(), indent=2))
        return 0 if decision.permits else 1

    resource = resources.files("pyconsent").joinpath("vectors/evaluate.v1.json")
    if args.path:
        print(resource)
    else:
        sys.stdout.write(resource.read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
