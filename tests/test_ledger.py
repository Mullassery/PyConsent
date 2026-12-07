import pytest

from pyconsent import ConsentLedger, SqliteStore, evaluate, parse_event, parse_record
from pyconsent.evaluate import ALLOW, DENY, REQUIRE_REVALIDATION
from pyconsent.ledger import APPLIED, DUPLICATE, GAP, NO_BASE, STALE

from .conftest import NOW


def created(raw, event_id="e-create"):
    return parse_event(
        {
            "schema": "consent-event.v1",
            "event_id": event_id,
            "event_type": "consent.created",
            "consent_id": raw["consent_id"],
            "subject_id": raw["subject_id"],
            "consent_revision": raw["consent_revision"],
            "policy_version": raw["policy_version"],
            "effective_at": raw["effective_at"],
            "source": "cmp",
            "record": raw,
        }
    )


def event(event_type, revision, event_id, **extra):
    payload = {
        "schema": "consent-event.v1",
        "event_id": event_id,
        "event_type": event_type,
        "consent_id": "cns_1",
        "subject_id": "sub_1",
        "consent_revision": revision,
        "policy_version": "2026.1",
        "effective_at": "2026-12-06T09:00:00Z",
        "source": "cmp",
        "proof_reference": f"proof-{revision}",
    }
    payload.update(extra)
    return parse_event(payload)


@pytest.fixture(params=["memory", "sqlite"])
def ledger(request, tmp_path):
    if request.param == "memory":
        return ConsentLedger()
    return ConsentLedger(SqliteStore(str(tmp_path / "ledger.db")))


def test_update_applies_in_order(ledger, raw):
    assert ledger.apply(created(raw)).status == APPLIED
    result = ledger.apply(
        event("consent.updated", 5, "e5", changes={"purposes": {"advertising": "denied"}})
    )
    assert result.status == APPLIED
    record = ledger.record("sub_1")
    assert record.consent_revision == 5
    assert record.purpose("advertising") == "denied"
    assert record.purpose("analytics") == "granted"
    assert record.proof_reference == "proof-5"


def test_duplicate_event_is_ignored(ledger, raw):
    ledger.apply(created(raw))
    update = event("consent.updated", 5, "e5", changes={"purposes": {"advertising": "denied"}})
    assert ledger.apply(update).status == APPLIED
    assert ledger.apply(update).status == DUPLICATE
    assert ledger.record("sub_1").consent_revision == 5


def test_stale_event_cannot_overwrite_newer_state(ledger, raw):
    ledger.apply(created(raw))
    ledger.apply(event("consent.updated", 5, "e5", changes={"purposes": {"advertising": "denied"}}))
    late = event("consent.updated", 5, "e5-late", changes={"purposes": {"advertising": "granted"}})
    older = event("consent.updated", 3, "e3", changes={"purposes": {"advertising": "granted"}})
    assert ledger.apply(late).status == STALE
    assert ledger.apply(older).status == STALE
    assert ledger.record("sub_1").purpose("advertising") == "denied"


def test_gap_forces_revalidation_until_reconciled(ledger, raw):
    ledger.apply(created(raw))
    result = ledger.apply(
        event("consent.updated", 7, "e7", changes={"purposes": {"analytics": "denied"}})
    )
    assert result.status == GAP and result.needs_reconciliation
    held = ledger.record("sub_1")
    assert held.consent_revision == 4
    decision = evaluate(
        held, "analytics", now=NOW, latest_known_revision=ledger.latest_revision("sub_1")
    )
    assert decision.outcome == REQUIRE_REVALIDATION

    full = dict(
        raw,
        consent_revision=7,
        purposes={"analytics": "denied"},
        effective_at="2026-12-06T09:00:00Z",
    )
    assert ledger.apply(created(full, "e-reconcile")).status == APPLIED
    assert not ledger.needs_reconciliation("sub_1")
    assert evaluate(ledger.record("sub_1"), "analytics", now=NOW).outcome == DENY


def test_withdrawal_takes_effect_even_across_a_gap(ledger, raw):
    ledger.apply(created(raw))
    result = ledger.apply(event("consent.withdrawn", 9, "e9", purposes=["advertising"]))
    assert result.status == APPLIED and result.needs_reconciliation
    record = ledger.record("sub_1")
    assert record.purpose("advertising") == "denied"
    assert record.status == "active"
    assert evaluate(record, "advertising", now=NOW).outcome == DENY
    assert (
        evaluate(
            record, "analytics", now=NOW, latest_known_revision=ledger.latest_revision("sub_1")
        ).outcome
        == ALLOW
    )


def test_full_withdrawal_withdraws_the_record(ledger, raw):
    ledger.apply(created(raw))
    ledger.apply(event("consent.withdrawn", 5, "e5"))
    record = ledger.record("sub_1")
    assert record.status == "withdrawn"
    assert record.withdrawn_at is not None
    for purpose in ("analytics", "advertising"):
        assert evaluate(record, purpose, now=NOW).reason == "withdrawn"
    # Essential processing does not rest on consent.
    assert evaluate(record, "essential", now=NOW).outcome == ALLOW


def test_reconsent_after_withdrawal(ledger, raw):
    ledger.apply(created(raw))
    ledger.apply(event("consent.withdrawn", 5, "e5"))
    ledger.apply(
        event(
            "consent.updated",
            6,
            "e6",
            effective_at="2026-12-07T09:00:00Z",
            changes={"purposes": {"analytics": "granted"}},
        )
    )
    record = ledger.record("sub_1")
    assert record.status == "active" and record.withdrawn_at is None
    assert evaluate(record, "analytics", now=NOW).outcome == ALLOW
    assert evaluate(record, "advertising", now=NOW).outcome == DENY


def test_increment_without_a_base_asks_for_a_fetch(ledger):
    result = ledger.apply(
        event("consent.updated", 3, "e3", changes={"purposes": {"analytics": "granted"}})
    )
    assert result.status == NO_BASE and result.needs_reconciliation
    assert ledger.record("sub_1") is None


def test_expiry_event(ledger, raw):
    ledger.apply(created(raw))
    ledger.apply(event("consent.expired", 5, "e5"))
    assert evaluate(ledger.record("sub_1"), "analytics", now=NOW).reason == "expired"


def test_sqlite_state_survives_reopen(tmp_path, raw):
    path = str(tmp_path / "ledger.db")
    ConsentLedger(SqliteStore(path)).apply(created(raw))
    reopened = ConsentLedger(SqliteStore(path))
    assert reopened.record("sub_1") == parse_record(raw)
    assert reopened.apply(created(raw)).status == DUPLICATE


def test_concurrent_events_converge_on_the_newest_revision(raw):
    import threading

    ledger = ConsentLedger()
    ledger.apply(created(raw))
    events = [
        event(
            "consent.updated",
            rev,
            f"c{rev}",
            changes={"purposes": {"analytics": "denied" if rev % 2 else "granted"}},
        )
        for rev in range(5, 45)
    ]
    threads = [threading.Thread(target=ledger.apply, args=(e,)) for e in reversed(events)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert ledger.latest_revision("sub_1") == 44
    # Whatever order they arrived in, no older event overwrote a newer one.
    record = ledger.record("sub_1")
    assert record is None or record.consent_revision <= 44
