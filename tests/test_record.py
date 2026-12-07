import pytest

from pyconsent import ConsentValidationError, UnsupportedSchemaError, parse_record
from pyconsent.record import DENIED, GRANTED, NOT_COLLECTED


def test_valid_record_round_trips(raw):
    record = parse_record(raw)
    assert record.purpose("analytics") == GRANTED
    assert record.purpose("marketing_email") == NOT_COLLECTED
    assert parse_record(record.to_dict()) == record


def test_booleans_map_to_states(raw):
    raw["purposes"] = {"analytics": True, "advertising": False}
    record = parse_record(raw)
    assert record.purpose("analytics") == GRANTED
    assert record.purpose("advertising") == DENIED


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"consent_revision": 0}, "consent_revision"),
        ({"consent_revision": True}, "consent_revision"),
        ({"status": "maybe"}, "status"),
        ({"purposes": {"astrology": "granted"}}, "unknown purpose"),
        ({"purposes": {"analytics": "yes"}}, "purposes.analytics"),
        ({"purposes": {}}, "purposes"),
        ({"collected_at": "2026-12-01T08:30:00"}, "timezone"),
        ({"effective_at": "2026-11-01T00:00:00Z"}, "effective_at"),
        ({"status": "withdrawn"}, "withdrawn_at"),
        ({"withdrawn_at": "2026-12-02T00:00:00Z"}, "active record"),
        ({"expires_at": "2026-11-30T00:00:00Z"}, "expires_at"),
        ({"jurisdiction": "India"}, "jurisdiction"),
        ({"vendors": {"Meta Pixel": "granted"}}, "vendor id"),
        ({"surprise": 1}, "unknown fields"),
        ({"subject_id": ""}, "missing"),
    ],
)
def test_invalid_records_are_rejected(raw, patch, message):
    raw.update(patch)
    with pytest.raises(ConsentValidationError, match=message):
        parse_record(raw)


def test_future_schema_is_not_read_as_v1(raw):
    raw["schema"] = "consent.v2"
    with pytest.raises(UnsupportedSchemaError):
        parse_record(raw)
