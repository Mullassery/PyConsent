"""Evaluate one processing request against a consent record.

``evaluate`` answers a narrow question: does the CMP's last decision, as held
in this record, permit *this* purpose for *this* destination right now? It
never grants anything the record does not grant. When it cannot tell, it
says so (``UNKNOWN`` or ``REQUIRE_REVALIDATION``) and the caller treats that
as not permitted.

Outcomes:

``ALLOW``                 the purpose (and the destination's vendor) is granted
``RESTRICT``              granted, but only after the listed obligations run
                          (for example dropping direct identifiers)
``DENY``                  denied or withdrawn
``UNKNOWN``               no usable decision: no record, purpose not collected,
                          unknown destination, record not yet effective
``REQUIRE_REVALIDATION``  the record may be out of date: expired, invalidated,
                          older than a known revision, older than the allowed
                          cache age, or collected under another policy version

Purposes whose legal basis is not consent (``essential``, ``transactional``
in the default taxonomy) return ``ALLOW`` with reason ``legal_basis`` and the
basis named: that processing must be justified by the organization's own
policy, which this package does not evaluate.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from .errors import ConsentValidationError
from .record import (
    DENIED,
    EXPIRED,
    GRANTED,
    INVALIDATED,
    NOT_COLLECTED,
    WITHDRAWN,
    ConsentRecord,
    format_time,
    parse_record,
)
from .taxonomy import CONSENT, DEFAULT_TAXONOMY, Taxonomy

ALLOW = "ALLOW"
RESTRICT = "RESTRICT"
DENY = "DENY"
UNKNOWN = "UNKNOWN"
REQUIRE_REVALIDATION = "REQUIRE_REVALIDATION"
OUTCOMES = (ALLOW, RESTRICT, DENY, UNKNOWN, REQUIRE_REVALIDATION)

DROP_DIRECT_IDENTIFIERS = "drop_direct_identifiers"


@dataclass(frozen=True)
class Destination:
    """What a destination needs: its vendor (if any) and the purposes it serves."""

    name: str
    vendor: str | None = None
    purposes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Policy:
    """Organization policy the evaluator applies on top of the record.

    ``destinations``           known destinations; an unknown one is ``UNKNOWN``
    ``require_vendor_consent`` a destination's vendor must be granted explicitly
                               (``not_collected`` is ``UNKNOWN``); when false,
                               only an explicit vendor denial blocks
    ``minimize_for``           purposes allowed only without direct identifiers
                               (``RESTRICT`` with ``drop_direct_identifiers``)
    ``current_policy_version`` records collected under another version need
                               revalidation; ``None`` skips the check
    ``max_record_age``         a record fetched longer ago than this needs
                               revalidation; ``None`` skips the check
    """

    taxonomy: Taxonomy = DEFAULT_TAXONOMY
    destinations: Mapping[str, Destination] = field(default_factory=dict)
    require_vendor_consent: bool = True
    minimize_for: frozenset[str] = frozenset()
    current_policy_version: str | None = None
    max_record_age: timedelta | None = None


DEFAULT_POLICY = Policy()


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str
    purpose: str
    destination: str | None
    operation: str
    evaluated_at: datetime
    consent_id: str | None = None
    consent_revision: int | None = None
    policy_version: str | None = None
    legal_basis: str | None = None
    obligations: tuple[str, ...] = ()

    @property
    def permits(self) -> bool:
        """True only for ALLOW and RESTRICT (after its obligations)."""
        return self.outcome in (ALLOW, RESTRICT)

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "reason": self.reason,
            "purpose": self.purpose,
            "destination": self.destination,
            "operation": self.operation,
            "evaluated_at": format_time(self.evaluated_at),
            "consent_id": self.consent_id,
            "consent_revision": self.consent_revision,
            "policy_version": self.policy_version,
            "legal_basis": self.legal_basis,
            "obligations": list(self.obligations),
        }


def evaluate(
    record: Any,
    purpose: str,
    destination: str | None = None,
    operation: str = "process",
    *,
    policy: Policy = DEFAULT_POLICY,
    now: datetime | None = None,
    fetched_at: datetime | None = None,
    latest_known_revision: int | None = None,
) -> Decision:
    """Decide whether ``purpose`` (to ``destination``) is permitted now.

    ``record`` may be a :class:`ConsentRecord`, a raw ``consent.v1`` mapping
    (validated here; an invalid one is ``UNKNOWN``) or ``None``.
    ``fetched_at`` is when the caller obtained the record (for cache age).
    ``latest_known_revision`` is the newest revision the caller has seen for
    this subject, for example from a withdrawal event processed after the
    record was cached; an older record then needs revalidation.
    """
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)

    def decide(
        outcome: str,
        reason: str,
        rec: ConsentRecord | None = None,
        basis: str | None = None,
        obligations: tuple[str, ...] = (),
    ) -> Decision:
        return Decision(
            outcome=outcome,
            reason=reason,
            purpose=purpose,
            destination=destination,
            operation=operation,
            evaluated_at=now,
            consent_id=rec.consent_id if rec else None,
            consent_revision=rec.consent_revision if rec else None,
            policy_version=rec.policy_version if rec else None,
            legal_basis=basis,
            obligations=obligations,
        )

    taxonomy = policy.taxonomy
    if not taxonomy.knows(purpose):
        return decide(UNKNOWN, "unknown_purpose")
    basis = taxonomy.basis(purpose)

    target: Destination | None = None
    if destination is not None:
        target = policy.destinations.get(destination)
        if target is None:
            return decide(UNKNOWN, "unknown_destination", basis=basis)
        if target.purposes and purpose not in target.purposes:
            return decide(DENY, "purpose_not_served_by_destination", basis=basis)

    if basis != CONSENT:
        return decide(ALLOW, "legal_basis", basis=basis)

    if record is None:
        return decide(UNKNOWN, "no_record", basis=basis)
    if not isinstance(record, ConsentRecord):
        try:
            record = parse_record(record, taxonomy)
        except ConsentValidationError:
            return decide(UNKNOWN, "invalid_record", basis=basis)

    rec: ConsentRecord = record
    if rec.status == WITHDRAWN or (rec.withdrawn_at is not None and rec.withdrawn_at <= now):
        return decide(DENY, "withdrawn", rec, basis)
    if latest_known_revision is not None and rec.consent_revision < latest_known_revision:
        return decide(REQUIRE_REVALIDATION, "stale_revision", rec, basis)
    if rec.status == INVALIDATED:
        return decide(REQUIRE_REVALIDATION, "invalidated", rec, basis)
    if rec.status == EXPIRED or (rec.expires_at is not None and rec.expires_at <= now):
        return decide(REQUIRE_REVALIDATION, "expired", rec, basis)
    if rec.effective_at > now:
        return decide(UNKNOWN, "not_yet_effective", rec, basis)
    if (
        policy.current_policy_version is not None
        and rec.policy_version != policy.current_policy_version
    ):
        return decide(REQUIRE_REVALIDATION, "policy_version_changed", rec, basis)
    if policy.max_record_age is not None and (
        fetched_at is None or now - fetched_at.astimezone(timezone.utc) > policy.max_record_age
    ):
        return decide(REQUIRE_REVALIDATION, "stale_cache", rec, basis)

    state = rec.purpose(purpose)
    if state == DENIED:
        return decide(DENY, "purpose_denied", rec, basis)
    if state == NOT_COLLECTED:
        return decide(UNKNOWN, "purpose_not_collected", rec, basis)

    if target is not None and target.vendor is not None:
        vendor_state = rec.vendor(target.vendor)
        if vendor_state == DENIED:
            return decide(DENY, "vendor_denied", rec, basis)
        if vendor_state == NOT_COLLECTED and policy.require_vendor_consent:
            return decide(UNKNOWN, "vendor_not_collected", rec, basis)

    assert state == GRANTED
    if purpose in policy.minimize_for:
        return decide(RESTRICT, "granted_minimized", rec, basis, (DROP_DIRECT_IDENTIFIERS,))
    return decide(ALLOW, "granted", rec, basis)
