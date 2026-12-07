"""Consent change events (``consent-event.v1``) and their signatures.

Event types:

``consent.created``     carries a full ``record`` (revision 1 or later)
``consent.updated``     carries ``changes``: purposes/vendors and their new state
``consent.withdrawn``   withdraws ``purposes`` (all consent purposes when empty)
``consent.expired``     marks the record expired
``consent.reconciled``  carries a full ``record`` fetched from the CMP; it
                        replaces local state when its revision is not older

Every event names the ``consent_revision`` it produces. Events are signed by
the sender with HMAC-SHA256 over ``"<timestamp>.<raw body>"`` and sent with a
``Consent-Signature: t=<unix seconds>,v1=<hex>`` header.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .errors import ConsentValidationError, SignatureError, UnsupportedSchemaError
from .record import ConsentRecord, _choice, parse_record, parse_time
from .taxonomy import DEFAULT_TAXONOMY, Taxonomy

EVENT_SCHEMA = "consent-event.v1"
CREATED = "consent.created"
UPDATED = "consent.updated"
WITHDRAWN_EVENT = "consent.withdrawn"
EXPIRED_EVENT = "consent.expired"
RECONCILED = "consent.reconciled"
EVENT_TYPES = frozenset({CREATED, UPDATED, WITHDRAWN_EVENT, EXPIRED_EVENT, RECONCILED})

_FIELDS = frozenset(
    {
        "schema",
        "event_id",
        "event_type",
        "consent_id",
        "subject_id",
        "consent_revision",
        "policy_version",
        "effective_at",
        "source",
        "proof_reference",
        "changes",
        "purposes",
        "record",
    }
)
_EVENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SIGNATURE = re.compile(r"^t=(\d{1,12}),v1=([0-9a-f]{64})$")


@dataclass(frozen=True)
class ConsentEvent:
    event_id: str
    event_type: str
    consent_id: str
    subject_id: str
    consent_revision: int
    policy_version: str
    effective_at: datetime
    source: str
    proof_reference: str | None = None
    purpose_changes: dict[str, str] = field(default_factory=dict)
    vendor_changes: dict[str, str] = field(default_factory=dict)
    withdrawn_purposes: tuple[str, ...] = ()
    record: ConsentRecord | None = None

    @property
    def changed_purposes(self) -> tuple[str, ...]:
        if self.record is not None:
            return tuple(sorted(self.record.purposes))
        return tuple(sorted(set(self.purpose_changes) | set(self.withdrawn_purposes)))


def parse_event(payload: Any, taxonomy: Taxonomy = DEFAULT_TAXONOMY) -> ConsentEvent:
    if not isinstance(payload, Mapping):
        raise ConsentValidationError("consent event must be a JSON object")
    if payload.get("schema") != EVENT_SCHEMA:
        raise UnsupportedSchemaError(
            f"unsupported event schema {payload.get('schema')!r}; this version reads {EVENT_SCHEMA}"
        )
    unknown = sorted(set(payload) - _FIELDS)
    if unknown:
        raise ConsentValidationError(f"unknown fields in consent event: {unknown}")
    event_type = payload.get("event_type")
    if event_type not in EVENT_TYPES:
        raise ConsentValidationError(f"event_type must be one of {sorted(EVENT_TYPES)}")
    event_id = payload.get("event_id")
    if not isinstance(event_id, str) or not _EVENT_ID.match(event_id):
        raise ConsentValidationError("event_id must be an identifier (max 128 chars)")
    revision = payload.get("consent_revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ConsentValidationError("consent_revision must be an integer >= 1")
    for name in ("consent_id", "subject_id", "policy_version", "source"):
        if not isinstance(payload.get(name), str) or not payload.get(name):
            raise ConsentValidationError(f"{name} is required")
    effective_at = parse_time(payload.get("effective_at"), "effective_at")

    record = None
    purpose_changes: dict[str, str] = {}
    vendor_changes: dict[str, str] = {}
    withdrawn: tuple[str, ...] = ()
    if event_type in (CREATED, RECONCILED):
        record = parse_record(payload.get("record"), taxonomy)
        if (record.subject_id, record.consent_revision) != (payload["subject_id"], revision):
            raise ConsentValidationError(
                "record subject_id and consent_revision must match the event"
            )
    elif event_type == UPDATED:
        changes = payload.get("changes")
        if not isinstance(changes, Mapping) or not changes:
            raise ConsentValidationError("consent.updated requires a non-empty changes object")
        for name, value in (changes.get("purposes") or {}).items():
            if not taxonomy.knows(name):
                raise ConsentValidationError(f"unknown purpose {name!r}")
            purpose_changes[name] = _choice(value, f"changes.purposes.{name}")
        for name, value in (changes.get("vendors") or {}).items():
            vendor_changes[str(name)] = _choice(value, f"changes.vendors.{name}")
        if set(changes) - {"purposes", "vendors"} or not (purpose_changes or vendor_changes):
            raise ConsentValidationError("changes may hold only non-empty purposes and vendors")
    elif event_type == WITHDRAWN_EVENT:
        purposes = payload.get("purposes") or []
        if not isinstance(purposes, list) or any(not taxonomy.knows(p) for p in purposes):
            raise ConsentValidationError("purposes must be a list of known purposes")
        withdrawn = tuple(purposes)

    return ConsentEvent(
        event_id=event_id,
        event_type=event_type,
        consent_id=payload["consent_id"],
        subject_id=payload["subject_id"],
        consent_revision=revision,
        policy_version=payload["policy_version"],
        effective_at=effective_at,
        source=payload["source"],
        proof_reference=payload.get("proof_reference"),
        purpose_changes=purpose_changes,
        vendor_changes=vendor_changes,
        withdrawn_purposes=withdrawn,
        record=record,
    )


def sign(secret: bytes, body: bytes, timestamp: int | None = None) -> str:
    """Return a ``Consent-Signature`` header value for ``body``."""
    if not secret:
        raise SignatureError("signing secret is empty")
    ts = int(time.time()) if timestamp is None else int(timestamp)
    mac = hmac.new(secret, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify(
    secret: bytes,
    body: bytes,
    header: str | None,
    *,
    tolerance_seconds: int = 300,
    now: float | None = None,
) -> None:
    """Raise :class:`SignatureError` unless ``header`` signs ``body``.

    The timestamp must be within ``tolerance_seconds`` of ``now`` so a
    captured event cannot be replayed later.
    """
    if not secret:
        raise SignatureError("verification secret is empty")
    match = _SIGNATURE.match(header or "")
    if not match:
        raise SignatureError("missing or malformed Consent-Signature header")
    ts = int(match.group(1))
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance_seconds:
        raise SignatureError("signature timestamp is outside the allowed window")
    expected = hmac.new(secret, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, match.group(2)):
        raise SignatureError("signature does not match")
