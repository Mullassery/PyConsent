from datetime import timedelta

from pyconsent import (
    ConsentClient,
    ConsentMetrics,
    Destination,
    Policy,
    StaticCmp,
    audit_entry,
    parse_event,
    parse_record,
    subject_ref,
)
from pyconsent.evaluate import ALLOW, DENY, REQUIRE_REVALIDATION, UNKNOWN

from .conftest import NOW

POLICY = Policy(
    destinations={
        "meta_capi": Destination("meta_capi", "meta", frozenset({"advertising"})),
        "ga4": Destination("ga4", "google", frozenset({"analytics"})),
    }
)


def client(raw, **policy):
    cmp = StaticCmp([parse_record(raw)])
    return cmp, ConsentClient(cmp, Policy(**{**POLICY.__dict__, **policy}), clock=lambda: NOW)


def test_fetches_once_then_uses_the_ledger(raw):
    cmp, consent = client(raw)
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    assert cmp.calls == 1


def test_withdrawal_event_wins_over_cached_record(raw):
    _cmp, consent = client(raw)
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    consent.ledger.apply(
        parse_event(
            {
                "schema": "consent-event.v1",
                "event_id": "w5",
                "event_type": "consent.withdrawn",
                "consent_id": "cns_1",
                "subject_id": "sub_1",
                "consent_revision": 5,
                "policy_version": "2026.1",
                "effective_at": "2026-12-07T11:00:00Z",
                "source": "cmp",
            }
        )
    )
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == DENY


def test_cmp_down_without_a_record_is_unknown(raw):
    cmp, consent = client(raw)
    cmp.available = False
    decision = consent.evaluate("sub_1", "analytics", "ga4")
    assert decision.outcome == UNKNOWN and decision.reason == "cmp_unavailable"
    assert not decision.permits


def test_cmp_down_with_an_old_cached_record_needs_revalidation(raw):
    cmp, consent = client(raw, max_record_age=timedelta(minutes=5))
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    consent._clock = lambda: NOW + timedelta(hours=1)
    cmp.available = False
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == REQUIRE_REVALIDATION


def test_an_old_cached_record_is_fetched_again(raw):
    cmp, consent = client(raw, max_record_age=timedelta(minutes=5))
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    consent._clock = lambda: NOW + timedelta(hours=1)
    decision = consent.evaluate("sub_1", "analytics", "ga4")
    assert decision.outcome == ALLOW, decision.reason
    assert cmp.calls == 2
    # Fresh again: served from the ledger until it ages out once more.
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    assert cmp.calls == 2


def test_purpose_and_vendor_are_checked_per_destination(raw):
    _, consent = client(raw)
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    assert consent.evaluate("sub_1", "advertising", "meta_capi").reason == "vendor_denied"


def test_unknown_subject_is_unknown(raw):
    _, consent = client(raw)
    assert consent.evaluate("nobody", "analytics", "ga4").reason == "no_record"


def test_metrics_and_audit_hold_no_raw_identifier(raw):
    metrics = ConsentMetrics()
    cmp = StaticCmp([parse_record(dict(raw, subject_id="ada@example.com"))])
    consent = ConsentClient(cmp, POLICY, metrics=metrics, clock=lambda: NOW)
    decision = consent.evaluate("ada@example.com", "advertising", "meta_capi")
    entry = audit_entry(decision, "ada@example.com", b"k" * 32, actor="test")
    assert "ada@example.com" not in repr(entry)
    assert entry["subject_ref"] == subject_ref(b"k" * 32, "ada@example.com")
    snapshot = metrics.snapshot()
    assert snapshot["by_outcome"] == {DENY: 1}
    assert "ada" not in repr(snapshot)


def test_cmp_lagging_behind_a_gap_stays_fail_closed(raw):
    cmp, consent = client(raw)
    consent.evaluate("sub_1", "analytics", "ga4")
    # An update for revision 7 arrives before revisions 5-6: a gap.
    consent.ledger.apply(
        parse_event(
            {
                "schema": "consent-event.v1",
                "event_id": "u7",
                "event_type": "consent.updated",
                "consent_id": "cns_1",
                "subject_id": "sub_1",
                "consent_revision": 7,
                "policy_version": "2026.1",
                "effective_at": "2026-12-07T11:00:00Z",
                "source": "cmp",
                "changes": {"purposes": {"advertising": "granted"}},
            }
        )
    )
    # The CMP still serves revision 4, so nothing can be confirmed.
    decision = consent.evaluate("sub_1", "analytics", "ga4")
    assert decision.outcome == REQUIRE_REVALIDATION and decision.reason == "stale_revision"
    # Once the CMP serves revision 7, the ledger reconciles.
    cmp.records["sub_1"] = parse_record(dict(raw, consent_revision=7))
    assert consent.evaluate("sub_1", "analytics", "ga4").outcome == ALLOW
    assert not consent.ledger.needs_reconciliation("sub_1")
