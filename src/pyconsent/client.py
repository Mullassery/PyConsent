"""``ConsentClient``: evaluate a request for a subject, end to end.

Resolution order:

1. the ledger's record, when it holds one that needs no reconciliation and
   is not older than the policy's ``max_record_age``;
2. otherwise a fetch from the CMP, which is written back to the ledger only
   when it is not older than what the ledger has seen;
3. if the CMP is unavailable, the ledger's record if any (still subject to the
   policy's ``max_record_age``), else ``UNKNOWN`` with ``cmp_unavailable``.

A newer revision the ledger has seen (a withdrawal event, say) always wins
over an older fetched or cached record.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from .audit import ConsentMetrics
from .cmp import CmpClient, CmpUnavailable
from .evaluate import DEFAULT_POLICY, UNKNOWN, Decision, Policy, evaluate
from .ledger import ConsentLedger
from .record import ConsentRecord


class ConsentClient:
    def __init__(
        self,
        cmp: CmpClient,
        policy: Policy = DEFAULT_POLICY,
        ledger: ConsentLedger | None = None,
        metrics: ConsentMetrics | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.cmp = cmp
        self.policy = policy
        self.ledger = ledger or ConsentLedger(taxonomy=policy.taxonomy)
        self.metrics = metrics or ConsentMetrics()
        self._clock = clock
        self._fetched_at: dict[str, datetime] = {}

    def _stale(self, subject_id: str) -> bool:
        """True when the held record is older than ``policy.max_record_age``.

        Such a record would only ever evaluate to ``stale_cache``, so it must
        be fetched again rather than served from the ledger.
        """
        max_age = self.policy.max_record_age
        if max_age is None:
            return False
        fetched_at = self._fetched_at.get(subject_id)
        return fetched_at is None or self._clock() - fetched_at > max_age

    def resolve(self, subject_id: str) -> tuple[ConsentRecord | None, datetime | None, bool]:
        """Return ``(record, fetched_at, cmp_unavailable)`` for the subject."""
        held = self.ledger.record(subject_id)
        if (
            held is not None
            and not self.ledger.needs_reconciliation(subject_id)
            and not self._stale(subject_id)
        ):
            return held, self._fetched_at.get(subject_id), False
        try:
            fetched = self.cmp.fetch(subject_id)
        except CmpUnavailable:
            return held, self._fetched_at.get(subject_id), True
        now = self._clock()
        if fetched is not None and fetched.consent_revision >= self.ledger.latest_revision(
            subject_id
        ):
            from .events import RECONCILED, ConsentEvent

            self.ledger.apply(
                ConsentEvent(
                    event_id=f"fetch:{subject_id}:{fetched.consent_revision}:{now.timestamp()}",
                    event_type=RECONCILED,
                    consent_id=fetched.consent_id,
                    subject_id=subject_id,
                    consent_revision=fetched.consent_revision,
                    policy_version=fetched.policy_version,
                    effective_at=fetched.effective_at,
                    source=fetched.source,
                    record=fetched,
                )
            )
            self._fetched_at[subject_id] = now
            return fetched, now, False
        return held if fetched is None else fetched, now, False

    def evaluate(
        self,
        subject_id: str,
        purpose: str,
        destination: str | None = None,
        operation: str = "process",
    ) -> Decision:
        record, fetched_at, unavailable = self.resolve(subject_id)
        if record is None and unavailable:
            decision = evaluate(
                None, purpose, destination, operation, policy=self.policy, now=self._clock()
            )
            if decision.outcome == UNKNOWN:
                decision = Decision(**{**decision.__dict__, "reason": "cmp_unavailable"})
        else:
            decision = evaluate(
                record,
                purpose,
                destination,
                operation,
                policy=self.policy,
                now=self._clock(),
                fetched_at=fetched_at,
                latest_known_revision=self.ledger.latest_revision(subject_id) or None,
            )
        self.metrics.observe(decision)
        return decision
