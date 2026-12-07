"""Interface for reading consent from a CMP.

No vendor integration ships here. A deployment implements :class:`CmpClient`
for its CMP (OneTrust, Didomi, Usercentrics, Sourcepoint, ...) by mapping the
vendor's payload to ``consent.v1``. :class:`StaticCmp` is a test double.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from .record import ConsentRecord


class CmpUnavailable(Exception):
    """The CMP could not be reached; callers must not treat this as consent."""


class CmpClient(Protocol):
    def fetch(self, subject_id: str) -> ConsentRecord | None:
        """Authoritative record for ``subject_id``; ``None`` when none exists.

        Raises :class:`CmpUnavailable` when the CMP cannot answer.
        """


class StaticCmp:
    """In-memory CMP for tests. Set ``available = False`` to simulate an outage."""

    def __init__(self, records: Iterable[ConsentRecord] = ()) -> None:
        self.records: dict[str, ConsentRecord] = {r.subject_id: r for r in records}
        self.available = True
        self.calls = 0

    def fetch(self, subject_id: str) -> ConsentRecord | None:
        self.calls += 1
        if not self.available:
            raise CmpUnavailable("CMP is unavailable")
        return self.records.get(subject_id)
