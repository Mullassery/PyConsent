"""Generate src/pyconsent/vectors/evaluate.v1.json.

Every case carries its full record so a port in another language needs no
merging logic. Expected outcomes are written by hand below; the test suite
checks that the reference evaluator agrees and that the file is current.
"""

from __future__ import annotations

import copy
import json
import pathlib
import sys

NOW = "2026-12-07T12:00:00Z"
BASE = {
    "schema": "consent.v1",
    "consent_id": "cns_1",
    "subject_id": "sub_1",
    "source": "cmp",
    "policy_version": "2026.1",
    "consent_revision": 4,
    "jurisdiction": "IN",
    "status": "active",
    "purposes": {
        "essential": "granted",
        "analytics": "granted",
        "personalization": "denied",
        "advertising": "granted",
    },
    "vendors": {"google": "granted", "meta": "denied", "posthog": "granted"},
    "collected_at": "2026-12-01T08:30:00Z",
    "effective_at": "2026-12-01T08:30:00Z",
    "proof_reference": "cmp-receipt-1",
    "collection_context": "web",
}
POLICY = {
    "destinations": {
        "ga4": {"vendor": "google", "purposes": ["analytics", "advertising"]},
        "google_ads": {"vendor": "google", "purposes": ["advertising"]},
        "meta_capi": {"vendor": "meta", "purposes": ["advertising"]},
        "posthog": {"vendor": "posthog", "purposes": ["analytics"]},
        "tiktok": {"vendor": "tiktok", "purposes": ["advertising"]},
        "warehouse": {"purposes": ["analytics", "personalization", "transactional"]},
    },
    "require_vendor_consent": True,
    "minimize_for": [],
    "current_policy_version": None,
    "max_record_age_seconds": None,
}


def rec(**patch):
    out = copy.deepcopy(BASE)
    for key, value in patch.items():
        if value is None:
            out.pop(key, None)
        elif key in ("purposes", "vendors"):
            out[key].update(value)
        else:
            out[key] = value
    return out


CASES = [
    ("granted purpose, granted vendor", rec(), "analytics", "ga4", {}, "ALLOW", "granted"),
    ("granted purpose, no destination", rec(), "analytics", None, {}, "ALLOW", "granted"),
    ("denied purpose", rec(), "personalization", "warehouse", {}, "DENY", "purpose_denied"),
    (
        "purpose not collected",
        rec(),
        "marketing_email",
        None,
        {},
        "UNKNOWN",
        "purpose_not_collected",
    ),
    ("no record", None, "analytics", "ga4", {}, "UNKNOWN", "no_record"),
    (
        "vendor denied though purpose granted",
        rec(),
        "advertising",
        "meta_capi",
        {},
        "DENY",
        "vendor_denied",
    ),
    ("vendor not collected", rec(), "advertising", "tiktok", {}, "UNKNOWN", "vendor_not_collected"),
    (
        "vendor not collected, vendor consent not required",
        rec(),
        "advertising",
        "tiktok",
        {"policy": {"require_vendor_consent": False}},
        "ALLOW",
        "granted",
    ),
    (
        "analytics allowed does not allow advertising to meta",
        rec(),
        "advertising",
        "meta_capi",
        {},
        "DENY",
        "vendor_denied",
    ),
    (
        "destination does not serve purpose",
        rec(),
        "advertising",
        "posthog",
        {},
        "DENY",
        "purpose_not_served_by_destination",
    ),
    (
        "unknown destination",
        rec(),
        "analytics",
        "unlisted_pixel",
        {},
        "UNKNOWN",
        "unknown_destination",
    ),
    ("unknown purpose", rec(), "astrology", None, {}, "UNKNOWN", "unknown_purpose"),
    (
        "withdrawn record",
        rec(status="withdrawn", withdrawn_at="2026-12-05T10:00:00Z"),
        "analytics",
        "ga4",
        {},
        "DENY",
        "withdrawn",
    ),
    (
        "expired by status",
        rec(status="expired"),
        "analytics",
        "ga4",
        {},
        "REQUIRE_REVALIDATION",
        "expired",
    ),
    (
        "expired by expires_at",
        rec(expires_at="2026-12-06T00:00:00Z"),
        "analytics",
        "ga4",
        {},
        "REQUIRE_REVALIDATION",
        "expired",
    ),
    (
        "invalidated",
        rec(status="invalidated"),
        "analytics",
        "ga4",
        {},
        "REQUIRE_REVALIDATION",
        "invalidated",
    ),
    (
        "not yet effective",
        rec(effective_at="2026-12-08T00:00:00Z"),
        "analytics",
        "ga4",
        {},
        "UNKNOWN",
        "not_yet_effective",
    ),
    (
        "stale revision",
        rec(),
        "analytics",
        "ga4",
        {"latest_known_revision": 5},
        "REQUIRE_REVALIDATION",
        "stale_revision",
    ),
    (
        "current revision is not stale",
        rec(),
        "analytics",
        "ga4",
        {"latest_known_revision": 4},
        "ALLOW",
        "granted",
    ),
    (
        "withdrawal beats stale-revision check",
        rec(status="withdrawn", withdrawn_at="2026-12-05T10:00:00Z"),
        "analytics",
        "ga4",
        {"latest_known_revision": 9},
        "DENY",
        "withdrawn",
    ),
    (
        "policy version changed",
        rec(),
        "analytics",
        "ga4",
        {"policy": {"current_policy_version": "2027.1"}},
        "REQUIRE_REVALIDATION",
        "policy_version_changed",
    ),
    (
        "cache too old",
        rec(),
        "analytics",
        "ga4",
        {"policy": {"max_record_age_seconds": 300}, "fetched_at": "2026-12-07T11:00:00Z"},
        "REQUIRE_REVALIDATION",
        "stale_cache",
    ),
    (
        "cache fresh",
        rec(),
        "analytics",
        "ga4",
        {"policy": {"max_record_age_seconds": 300}, "fetched_at": "2026-12-07T11:58:00Z"},
        "ALLOW",
        "granted",
    ),
    (
        "cache age unknown",
        rec(),
        "analytics",
        "ga4",
        {"policy": {"max_record_age_seconds": 300}},
        "REQUIRE_REVALIDATION",
        "stale_cache",
    ),
    (
        "minimized purpose",
        rec(),
        "analytics",
        "ga4",
        {"policy": {"minimize_for": ["analytics"]}},
        "RESTRICT",
        "granted_minimized",
    ),
    ("essential uses its own legal basis", None, "essential", None, {}, "ALLOW", "legal_basis"),
    (
        "transactional uses its own legal basis even when withdrawn",
        rec(status="withdrawn", withdrawn_at="2026-12-05T10:00:00Z"),
        "transactional",
        "warehouse",
        {},
        "ALLOW",
        "legal_basis",
    ),
    (
        "invalid record (unknown field)",
        rec(extra_field="x"),
        "analytics",
        "ga4",
        {},
        "UNKNOWN",
        "invalid_record",
    ),
    (
        "future schema is not read as v1",
        rec(schema="consent.v2"),
        "analytics",
        "ga4",
        {},
        "UNKNOWN",
        "invalid_record",
    ),
    (
        "boolean choices are accepted",
        rec(purposes={"analytics": True}),
        "analytics",
        "ga4",
        {},
        "ALLOW",
        "granted",
    ),
    (
        "boolean false is a denial",
        rec(purposes={"analytics": False}),
        "analytics",
        "ga4",
        {},
        "DENY",
        "purpose_denied",
    ),
]


def build() -> dict:
    cases = []
    for name, record, purpose, destination, extra, outcome, reason in CASES:
        case = {
            "name": name,
            "record": record,
            "purpose": purpose,
            "destination": destination,
            "expect": {"outcome": outcome, "reason": reason},
        }
        policy = dict(POLICY)
        policy.update(extra.get("policy", {}))
        case["policy"] = policy
        for key in ("fetched_at", "latest_known_revision"):
            case[key] = extra.get(key)
        cases.append(case)
    return {"schema": "consent-vectors.v1", "now": NOW, "cases": cases}


def render() -> str:
    return json.dumps(build(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    target = pathlib.Path(__file__).resolve().parents[1] / "src/pyconsent/vectors/evaluate.v1.json"
    if "--check" in sys.argv:
        sys.exit(0 if target.read_text() == render() else 1)
    target.write_text(render())
    print(f"wrote {len(CASES)} cases to {target}")
