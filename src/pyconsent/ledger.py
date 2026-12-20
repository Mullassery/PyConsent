"""Apply consent events in revision order, idempotently.

The ledger keeps, per subject, the newest record and the highest revision
seen. It enforces the event rules every consumer needs:

* a duplicate ``event_id`` is ignored (``duplicate``);
* an event whose revision is not newer than the current one is rejected
  (``stale``), so a late event can never overwrite a newer decision;
* an incremental event that skips a revision is not applied: the subject is
  marked as needing reconciliation (``gap``) and :meth:`latest_revision`
  reports the skipped-to revision, so ``evaluate`` returns
  ``REQUIRE_REVALIDATION`` for the old record until a full record arrives;
* a withdrawal always takes effect, even across a gap: it is applied to the
  record held so that processing stops at once, and reconciliation still
  follows.

Storage is pluggable (:class:`MemoryStore`, :class:`SqliteStore`).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass
from typing import Protocol

from .events import (
    CREATED,
    EXPIRED_EVENT,
    RECONCILED,
    UPDATED,
    WITHDRAWN_EVENT,
    ConsentEvent,
)
from .record import (
    ACTIVE,
    DENIED,
    EXPIRED,
    WITHDRAWN,
    ConsentRecord,
    parse_record,
)
from .taxonomy import CONSENT, DEFAULT_TAXONOMY, Taxonomy

APPLIED = "applied"
DUPLICATE = "duplicate"
STALE = "stale"
GAP = "gap"
NO_BASE = "no_base"


@dataclass(frozen=True)
class ApplyResult:
    status: str
    subject_id: str
    revision: int | None
    needs_reconciliation: bool = False

    @property
    def applied(self) -> bool:
        return self.status == APPLIED


class LedgerStore(Protocol):
    """Where the ledger keeps its state.

    A store that several processes can write to must also have a
    ``transaction()`` context manager that keeps other writers out from entry
    to exit. :meth:`ConsentLedger.apply` reads, decides and writes inside it;
    without one, an older event could overwrite a newer withdrawal.
    """

    def get(self, subject_id: str) -> tuple[ConsentRecord | None, int, bool]: ...
    def put(
        self, subject_id: str, record: ConsentRecord | None, latest: int, needs_reconciliation: bool
    ) -> None: ...
    def seen(self, event_id: str) -> bool: ...
    def mark_seen(self, event_id: str) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self._state: dict[str, tuple[ConsentRecord | None, int, bool]] = {}
        self._events: set[str] = set()

    def get(self, subject_id: str) -> tuple[ConsentRecord | None, int, bool]:
        return self._state.get(subject_id, (None, 0, False))

    def put(
        self, subject_id: str, record: ConsentRecord | None, latest: int, needs_reconciliation: bool
    ) -> None:
        self._state[subject_id] = (record, latest, needs_reconciliation)

    def seen(self, event_id: str) -> bool:
        return event_id in self._events

    def mark_seen(self, event_id: str) -> None:
        self._events.add(event_id)


class SqliteStore:
    """Durable store on the standard-library ``sqlite3`` module."""

    def __init__(self, path: str, taxonomy: Taxonomy = DEFAULT_TAXONOMY) -> None:
        self._taxonomy = taxonomy
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            path, timeout=30, check_same_thread=False, isolation_level=None
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS consent_state (subject_id TEXT PRIMARY KEY,"
            " record TEXT, latest_revision INTEGER NOT NULL, needs_reconciliation INTEGER NOT NULL)"
        )
        self._conn.execute("CREATE TABLE IF NOT EXISTS consent_events (event_id TEXT PRIMARY KEY)")

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Keep every other writer, in this process or another, out until done."""
        with self._lock:
            # IMMEDIATE takes the write lock before the first read, so what is
            # read here cannot change before it is written back.
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    def get(self, subject_id: str) -> tuple[ConsentRecord | None, int, bool]:
        with self._lock:
            row = self._conn.execute(
                "SELECT record, latest_revision, needs_reconciliation FROM consent_state"
                " WHERE subject_id = ?",
                (subject_id,),
            ).fetchone()
        if row is None:
            return None, 0, False
        record = parse_record(json.loads(row[0]), self._taxonomy) if row[0] else None
        return record, int(row[1]), bool(row[2])

    def put(
        self, subject_id: str, record: ConsentRecord | None, latest: int, needs_reconciliation: bool
    ) -> None:
        self._conn.execute(
            "INSERT INTO consent_state VALUES (?, ?, ?, ?) ON CONFLICT(subject_id) DO UPDATE SET"
            " record = excluded.record, latest_revision = excluded.latest_revision,"
            " needs_reconciliation = excluded.needs_reconciliation",
            (
                subject_id,
                json.dumps(record.to_dict()) if record else None,
                latest,
                int(needs_reconciliation),
            ),
        )

    def seen(self, event_id: str) -> bool:
        return (
            self._conn.execute(
                "SELECT 1 FROM consent_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            is not None
        )

    def mark_seen(self, event_id: str) -> None:
        self._conn.execute("INSERT OR IGNORE INTO consent_events VALUES (?)", (event_id,))


class ConsentLedger:
    def __init__(
        self, store: LedgerStore | None = None, taxonomy: Taxonomy = DEFAULT_TAXONOMY
    ) -> None:
        self._store: LedgerStore = store or MemoryStore()
        self._taxonomy = taxonomy
        self._lock = threading.Lock()

    def record(self, subject_id: str) -> ConsentRecord | None:
        return self._store.get(subject_id)[0]

    def latest_revision(self, subject_id: str) -> int:
        """Highest revision seen for the subject, applied or not."""
        return self._store.get(subject_id)[1]

    def needs_reconciliation(self, subject_id: str) -> bool:
        return self._store.get(subject_id)[2]

    def _transaction(self) -> AbstractContextManager[None]:
        begin = getattr(self._store, "transaction", None)
        return begin() if begin is not None else nullcontext()

    def apply(self, event: ConsentEvent) -> ApplyResult:
        with self._lock, self._transaction():
            subject = event.subject_id
            if self._store.seen(event.event_id):
                return ApplyResult(DUPLICATE, subject, self._store.get(subject)[1])
            current, latest, needs_reconciliation = self._store.get(subject)
            if event.event_type in (CREATED, RECONCILED):
                # A full record may arrive at the revision a gap announced; it
                # is stale only if older than that, or not newer than the
                # record already held.
                held = current.consent_revision if current else 0
                if event.consent_revision < latest or event.consent_revision <= held:
                    self._store.mark_seen(event.event_id)
                    return ApplyResult(STALE, subject, latest, needs_reconciliation)
                assert event.record is not None
                self._store.put(subject, event.record, event.consent_revision, False)
                self._store.mark_seen(event.event_id)
                return ApplyResult(APPLIED, subject, event.consent_revision)

            if event.consent_revision <= latest:
                self._store.mark_seen(event.event_id)
                return ApplyResult(STALE, subject, latest, needs_reconciliation)

            if current is None:
                # Nothing to apply an increment to. Remember the revision so an
                # older full record is treated as stale, and ask for a fetch.
                self._store.put(subject, None, event.consent_revision, True)
                self._store.mark_seen(event.event_id)
                return ApplyResult(NO_BASE, subject, event.consent_revision, True)

            gap = event.consent_revision != current.consent_revision + 1
            if event.event_type == WITHDRAWN_EVENT:
                updated = self._withdraw(current, event)
                self._store.put(subject, updated, event.consent_revision, gap)
                self._store.mark_seen(event.event_id)
                return ApplyResult(APPLIED, subject, event.consent_revision, gap)
            if gap:
                self._store.put(subject, current, event.consent_revision, True)
                self._store.mark_seen(event.event_id)
                return ApplyResult(GAP, subject, event.consent_revision, True)

            if event.event_type == UPDATED:
                purposes = dict(current.purposes)
                purposes.update(event.purpose_changes)
                vendors = dict(current.vendors)
                vendors.update(event.vendor_changes)
                updated = current.with_changes(
                    purposes=purposes,
                    vendors=vendors,
                    status=ACTIVE,
                    withdrawn_at=None,
                    consent_revision=event.consent_revision,
                    policy_version=event.policy_version,
                    effective_at=event.effective_at,
                    proof_reference=event.proof_reference or current.proof_reference,
                )
            else:
                assert event.event_type == EXPIRED_EVENT
                updated = current.with_changes(
                    status=EXPIRED,
                    consent_revision=event.consent_revision,
                    effective_at=event.effective_at,
                )
            self._store.put(subject, updated, event.consent_revision, False)
            self._store.mark_seen(event.event_id)
            return ApplyResult(APPLIED, subject, event.consent_revision)

    def _withdraw(self, current: ConsentRecord, event: ConsentEvent) -> ConsentRecord:
        consent_purposes = [
            p for p in self._taxonomy.purposes if self._taxonomy.basis(p) == CONSENT
        ]
        targets = event.withdrawn_purposes or tuple(consent_purposes)
        purposes = dict(current.purposes)
        for purpose in targets:
            purposes[purpose] = DENIED
        everything = set(consent_purposes) <= set(targets)
        return current.with_changes(
            purposes=purposes,
            status=WITHDRAWN if everything else current.status,
            withdrawn_at=event.effective_at if everything else current.withdrawn_at,
            consent_revision=event.consent_revision,
            effective_at=max(event.effective_at, current.effective_at),
            proof_reference=event.proof_reference or current.proof_reference,
        )
