import copy
from datetime import datetime, timezone

import pytest

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)

BASE = {
    "schema": "consent.v1",
    "consent_id": "cns_1",
    "subject_id": "sub_1",
    "source": "cmp",
    "policy_version": "2026.1",
    "consent_revision": 4,
    "status": "active",
    "purposes": {"analytics": "granted", "advertising": "granted", "personalization": "denied"},
    "vendors": {"google": "granted", "meta": "denied"},
    "collected_at": "2026-12-01T08:30:00Z",
    "effective_at": "2026-12-01T08:30:00Z",
}


@pytest.fixture
def raw():
    return copy.deepcopy(BASE)
