"""Privacy-safe audit entries and decision metrics.

Audit entries name the subject only by a keyed hash (:func:`subject_ref`), so
logs prove what was decided without holding the identifier itself. Use a
secret key from your secret manager; without the key the hash cannot be
reversed by guessing identifiers.
"""

from __future__ import annotations

import hashlib
import hmac
import threading
from collections import Counter
from datetime import datetime
from typing import Any

from .evaluate import Decision
from .record import format_time


def subject_ref(key: bytes, subject_id: str) -> str:
    """Stable, non-reversible reference for ``subject_id`` (32 hex chars)."""
    if not key:
        raise ValueError("subject_ref needs a non-empty key")
    return hmac.new(key, subject_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def audit_entry(
    decision: Decision, subject_id: str, key: bytes, actor: str, correlation_id: str | None = None
) -> dict[str, Any]:
    """An audit record for one decision. Contains no raw identifier."""
    entry = {
        "type": "consent.decision",
        "subject_ref": subject_ref(key, subject_id),
        "actor": actor,
        **decision.to_dict(),
    }
    if correlation_id:
        entry["correlation_id"] = correlation_id
    return entry


class ConsentMetrics:
    """In-process counters, labelled only by outcome, reason and destination."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.decisions: Counter = Counter()
        self.events: Counter = Counter()
        self.withdrawal_latency_seconds: list[float] = []

    def observe(self, decision: Decision) -> None:
        with self._lock:
            self.decisions[(decision.outcome, decision.reason, decision.destination or "")] += 1

    def observe_event(self, status: str) -> None:
        with self._lock:
            self.events[status] += 1

    def observe_withdrawal(self, effective_at: datetime, enforced_at: datetime) -> None:
        with self._lock:
            self.withdrawal_latency_seconds.append(
                max(0.0, (enforced_at - effective_at).total_seconds())
            )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            totals: Counter = Counter()
            for (outcome, _, _), count in self.decisions.items():
                totals[outcome] += count
            return {
                "evaluations": sum(totals.values()),
                "by_outcome": dict(totals),
                "by_reason": {f"{o}:{r}": c for (o, r, _), c in self.decisions.items()},
                "events": dict(self.events),
                "withdrawal_latency_seconds_max": max(self.withdrawal_latency_seconds, default=0.0),
            }


__all__ = ["ConsentMetrics", "audit_entry", "format_time", "subject_ref"]
