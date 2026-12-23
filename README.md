# pyconsent

<!-- badges:start -->
[![PyPI Version](https://img.shields.io/pypi/v/pyconsent?logo=pypi&logoColor=white)](https://pypi.org/project/pyconsent/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/pyconsent?label=downloads%2Fmonth&logo=pypi&logoColor=white)](https://pypistats.org/packages/pyconsent)
[![Python Versions](https://img.shields.io/badge/python-3.9%2B-blue?logo=python&logoColor=white)](https://pypi.org/project/pyconsent/)
[![License](https://img.shields.io/github/license/Mullassery/PyConsent)](https://github.com/Mullassery/PyConsent/blob/main/LICENSE)

[![CI](https://github.com/Mullassery/PyConsent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Mullassery/PyConsent/actions/workflows/ci.yml)

[![GitHub Stars](https://img.shields.io/github/stars/Mullassery/PyConsent?style=social)](https://github.com/Mullassery/PyConsent/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/Mullassery/PyConsent?style=social)](https://github.com/Mullassery/PyConsent/forks)
[![Last Commit](https://img.shields.io/github/last-commit/Mullassery/PyConsent)](https://github.com/Mullassery/PyConsent/commits/main)
[![Open Issues](https://img.shields.io/github/issues/Mullassery/PyConsent)](https://github.com/Mullassery/PyConsent/issues)
<!-- badges:end -->

The shared consent contract for the Mullassery MarTech stack. It gives every repo one
consent record shape, one strict validator, one way to apply consent change events, and
one `evaluate()` that answers the same question the same way everywhere.

**Ownership.** Your consent management platform (CMP) decides what a person has
consented to. pyconsent holds a copy of that decision and checks requests against it. It
never grants anything the CMP did not grant, and it ships no CMP vendor integration.

No dependencies. Python 3.9+.

```bash
pip install -e ".[dev]"
pytest
```

## What is tested

**Well**: automated tests run the real code, including failures, against the real database or service it needs. **Partly**: only some paths are tested, or a local stand-in replaces the outside service. **No**: no automated test runs it. Try anything not marked **Well** with your own setup before you rely on it.

| Area | Tested | How | Not tested |
|---|---|---|---|
| Records, validation and the shared decision rules | **Well** | 61 tests and shared examples, which PyTagShield and PyOutreach also pass | No known gap |
| Order of changes, repeats, late events | **Well** | Random histories compared with PyOutreach's own record | No known gap |
| Signed change events | **Well** | Real signatures, checked by PyOutreach | No known gap |
| Consent platforms (CMPs) | **No** | No test | It ships no connection to one: you send the records |

Last checked: 2026-12-23.

## The record: `consent.v1`

```json
{
  "schema": "consent.v1",
  "consent_id": "cns_12345",
  "subject_id": "sub_12345",
  "source": "cmp",
  "policy_version": "2026.1",
  "consent_revision": 4,
  "jurisdiction": "IN",
  "status": "active",
  "purposes": {"essential": "granted", "analytics": "granted", "advertising": "denied"},
  "vendors": {"google": "granted", "meta": "denied"},
  "collected_at": "2026-12-07T08:30:00Z",
  "effective_at": "2026-12-07T08:30:00Z",
  "proof_reference": "cmp-receipt-881",
  "collection_context": "web"
}
```

| Field | Rule |
| --- | --- |
| `schema` | `consent.v1`. Any other value is rejected, so a future `consent.v2` is never read as v1 |
| `consent_revision` | Integer ≥ 1, increasing with every CMP change. Stale revisions never overwrite newer ones |
| `status` | `active`, `withdrawn` (needs `withdrawn_at`), `expired`, `invalidated` |
| `purposes`, `vendors` | `granted`, `denied` or `not_collected`; booleans are read as granted/denied. A purpose that is missing is `not_collected`, and that is not permission |
| timestamps | RFC 3339 with a timezone; `effective_at` ≥ `collected_at`; `expires_at` > `effective_at` |
| `jurisdiction` | ISO 3166 (`IN`, `US-CA`) |
| `proof_reference` | Points at the CMP's own evidence record. pyconsent stores no proof itself |

Unknown fields and unknown purposes are rejected. The JSON Schemas are in
[`src/pyconsent/schema/`](src/pyconsent/schema); a test keeps them in step with the Python
validator.

### Purposes and legal basis

| Purpose | Default legal basis |
| --- | --- |
| `essential` | necessary |
| `transactional` | contract |
| `analytics`, `personalization`, `advertising`, `sale_sharing`, `marketing_email`, `marketing_calls` | consent |

Consent is not the only legal basis. A purpose processed on another basis returns `ALLOW`
with reason `legal_basis` and names the basis; the organization's own policy has to justify
that processing. This is an operational taxonomy, not a legal one. Review it with counsel
and pass your own `Taxonomy` where it differs.

## Evaluate

```python
from pyconsent import Destination, Policy, evaluate

policy = Policy(destinations={
    "ga4": Destination("ga4", vendor="google", purposes=frozenset({"analytics"})),
    "meta_capi": Destination("meta_capi", vendor="meta", purposes=frozenset({"advertising"})),
})
decision = evaluate(record, purpose="advertising", destination="meta_capi", policy=policy)
decision.outcome   # "DENY"
decision.reason    # "vendor_denied"
decision.permits   # False
```

| Outcome | Meaning | Typical reasons |
| --- | --- | --- |
| `ALLOW` | Purpose granted, and the destination's vendor granted | `granted`, `legal_basis` |
| `RESTRICT` | Granted, but only after the listed obligations run | `granted_minimized` (obligation `drop_direct_identifiers`) |
| `DENY` | Denied or withdrawn | `purpose_denied`, `vendor_denied`, `withdrawn`, `purpose_not_served_by_destination` |
| `UNKNOWN` | No usable decision | `no_record`, `invalid_record`, `purpose_not_collected`, `vendor_not_collected`, `unknown_destination`, `unknown_purpose`, `not_yet_effective`, `cmp_unavailable` |
| `REQUIRE_REVALIDATION` | The record may be out of date | `expired`, `invalidated`, `stale_revision`, `stale_cache`, `policy_version_changed` |

Only `ALLOW` and `RESTRICT` permit processing. Everything else is treated as not
permitted for that purpose. Each check is per purpose and per destination; there is no
global "consented" flag. A purchase event allowed for analytics to GA4 is not thereby
allowed for advertising to Meta.

`Policy` options:

| Option | Default | Effect |
| --- | --- | --- |
| `destinations` | `{}` | Known destinations; an unknown destination is `UNKNOWN` |
| `require_vendor_consent` | `True` | A destination's vendor must be granted; `not_collected` is `UNKNOWN` |
| `minimize_for` | none | Purposes allowed only without direct identifiers (`RESTRICT`) |
| `current_policy_version` | `None` | Records collected under another policy version need revalidation |
| `max_record_age` | `None` | Cached records older than this need revalidation |

## Change events: `consent-event.v1`

| Event | Carries |
| --- | --- |
| `consent.created` | a full `record` |
| `consent.updated` | `changes`: `{"purposes": {...}, "vendors": {...}}` |
| `consent.withdrawn` | `purposes` to withdraw (all consent purposes when empty) |
| `consent.expired` | — |
| `consent.reconciled` | a full `record` fetched from the CMP |

`ConsentLedger.apply(event)` enforces the ordering rules:

- A duplicate `event_id` is ignored.
- An event older than the current revision is rejected as `stale`.
- An update that skips a revision is held back as a `gap`. Until a full record arrives,
  `evaluate` returns `REQUIRE_REVALIDATION` (`stale_revision`).
- A withdrawal always takes effect at once, even across a gap.

`MemoryStore` and `SqliteStore` are included; implement `LedgerStore` for anything else.
Several processes can share one `SqliteStore` file. If yours can be shared too, give it a
`transaction()` context manager that keeps other writers out.

Senders sign events with HMAC-SHA256:

```python
from pyconsent import sign, verify, parse_event

header = sign(secret, body)                    # "t=1765100000,v1=<hex>"
verify(secret, body, header)                   # raises SignatureError; 300 s window
event = parse_event(json.loads(body))
```

## Putting it together: `ConsentClient`

```python
from pyconsent import ConsentClient

consent = ConsentClient(cmp=my_cmp_client, policy=policy)
decision = consent.evaluate("sub_12345", "advertising", "meta_capi")
if decision.permits:
    send()
```

`my_cmp_client` implements `CmpClient.fetch(subject_id)` for your CMP. The client uses
the ledger's record first and fetches from the CMP when there is none, or when a gap needs
reconciling. If the CMP is down and nothing is held, the result is `UNKNOWN`
(`cmp_unavailable`). Withdrawal events applied to the ledger override any cached record,
so enforcement does not wait for a webhook round trip.

## Audit and metrics

`audit_entry(decision, subject_id, key, actor)` records a decision with a keyed hash of
the subject (`subject_ref`) instead of the identifier. `ConsentMetrics` counts evaluations
by outcome, reason and destination, events by apply status, and withdrawal latency. Neither
holds a raw identifier. Keep the hashing key in your secret manager.

## Conformance vectors for other languages

[`vectors/evaluate.v1.json`](src/pyconsent/vectors/evaluate.v1.json) has 31 cases. Each
holds a full record, a policy, the request and the expected outcome and reason. The Rust
evaluators in PyTagShield, PyCustomerHub and PyReverseETL copy this file and must pass
every case. `pyconsent vectors --path` prints where it is installed. Regenerate it with
`python tools/gen_vectors.py`; a test fails if it is out of date.

## CLI

```bash
pyconsent validate record.json event.json
pyconsent evaluate record.json --purpose advertising --destination meta_capi --policy policy.json
pyconsent vectors --path
```

## Who does what in the stack

| Repo | Consent responsibility |
| --- | --- |
| CMP (external) | Decides; holds proof |
| pyconsent | Contract, validation, event ordering, `evaluate`, conformance vectors |
| StatGuardian | Validates consent metadata in data moving between repos |
| PyTagShield | Enforces per event before routing |
| PyCustomerHub | Keeps per-profile consent history; enforces at activation; propagates withdrawal |
| PyReverseETL | Re-checks consent per record immediately before export |
| Voxora-Studio | Re-checks before every dial |
| Squid-CRM | Shows consent; never decides it |
| PyTagManager | Audits tags against consent requirements |
| OmniPilot | Tests consent journeys end to end |

## Security

- No raw identifiers in audit entries or metrics.
- Event signatures use constant-time comparison and a replay window.
- Missing, invalid, expired or unverifiable consent never permits consent-based processing.

## Known limitations

- No CMP vendor adapters. Implement `CmpClient` for yours.
- The legal-basis column is configuration, not legal advice. pyconsent does not evaluate
  legitimate-interest balancing, objections or jurisdiction-specific rules such as India's
  TRAI DND registry. Those belong to the enforcing repo's own policy (for calls, Voxora).
- Use of pyconsent does not by itself make a system compliant with any regulation.
