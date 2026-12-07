import json

import pytest

from pyconsent import ConsentValidationError, SignatureError, parse_event, sign, verify


def test_signature_round_trip():
    body = json.dumps({"event_id": "e1"}).encode()
    header = sign(b"secret", body, timestamp=1_000)
    verify(b"secret", body, header, now=1_010)


@pytest.mark.parametrize(
    "header, now",
    [
        (None, 1_000),
        ("v1=abc", 1_000),
        ("t=1000,v1=" + "0" * 64, 1_000),
    ],
)
def test_bad_signatures_are_rejected(header, now):
    with pytest.raises(SignatureError):
        verify(b"secret", b"{}", header, now=now)


def test_tampered_body_and_old_timestamp_are_rejected():
    header = sign(b"secret", b'{"a":1}', timestamp=1_000)
    with pytest.raises(SignatureError, match="does not match"):
        verify(b"secret", b'{"a":2}', header, now=1_000)
    with pytest.raises(SignatureError, match="window"):
        verify(b"secret", b'{"a":1}', header, now=2_000)
    with pytest.raises(SignatureError):
        verify(b"other", b'{"a":1}', header, now=1_000)


def base_event(**extra):
    payload = {
        "schema": "consent-event.v1",
        "event_id": "e1",
        "event_type": "consent.updated",
        "consent_id": "c",
        "subject_id": "s",
        "consent_revision": 2,
        "policy_version": "1",
        "effective_at": "2026-12-01T00:00:00Z",
        "source": "cmp",
        "changes": {"purposes": {"analytics": False}},
    }
    payload.update(extra)
    return payload


def test_event_validation():
    assert parse_event(base_event()).purpose_changes == {"analytics": "denied"}
    for bad in (
        base_event(schema="consent-event.v2"),
        base_event(event_type="consent.maybe"),
        base_event(changes={}),
        base_event(changes={"purposes": {"astrology": True}}),
        base_event(consent_revision=0),
        base_event(unexpected=1),
        base_event(event_type="consent.withdrawn", changes=None, purposes=["astrology"]),
        base_event(event_type="consent.created", changes=None, record={"schema": "consent.v1"}),
    ):
        with pytest.raises(ConsentValidationError):
            parse_event(bad)
