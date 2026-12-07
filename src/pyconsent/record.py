"""The canonical consent record (``consent.v1``) and its strict validator.

A record is one subject's consent state as the CMP last decided it. It is a
copy of the CMP's decision, never a decision of its own: nothing in this
package can turn a missing or invalid record into permission.

Purpose and vendor values are ``"granted"``, ``"denied"`` or
``"not_collected"``. Booleans are accepted on input (``true`` -> granted,
``false`` -> denied) because many CMPs emit them; a purpose that is absent
from the record is ``not_collected``, which is not permission.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from .errors import ConsentValidationError, UnsupportedSchemaError
from .taxonomy import DEFAULT_TAXONOMY, Taxonomy

SCHEMA = "consent.v1"
SUPPORTED_SCHEMAS = frozenset({SCHEMA})

GRANTED = "granted"
DENIED = "denied"
NOT_COLLECTED = "not_collected"
CHOICE_STATES = frozenset({GRANTED, DENIED, NOT_COLLECTED})

ACTIVE = "active"
WITHDRAWN = "withdrawn"
EXPIRED = "expired"
INVALIDATED = "invalidated"
RECORD_STATUSES = frozenset({ACTIVE, WITHDRAWN, EXPIRED, INVALIDATED})

_FIELDS = frozenset(
    {
        "schema",
        "consent_id",
        "subject_id",
        "source",
        "policy_version",
        "consent_revision",
        "jurisdiction",
        "jurisdiction_policy",
        "status",
        "purposes",
        "vendors",
        "collected_at",
        "effective_at",
        "withdrawn_at",
        "expires_at",
        "proof_reference",
        "collection_context",
    }
)
_REQUIRED = (
    "schema",
    "consent_id",
    "subject_id",
    "source",
    "policy_version",
    "consent_revision",
    "status",
    "purposes",
    "collected_at",
    "effective_at",
)
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,255}$")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_JURISDICTION = re.compile(r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")
_CONTEXTS = frozenset({"web", "app", "form", "call_centre", "in_store", "email", "api", "other"})


def parse_time(value: Any, name: str) -> datetime:
    """Parse an RFC 3339 timestamp that carries a timezone."""
    if not isinstance(value, str) or not value:
        raise ConsentValidationError(f"{name} must be an RFC 3339 timestamp string")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ConsentValidationError(f"{name} is not a valid RFC 3339 timestamp") from None
    if parsed.tzinfo is None:
        raise ConsentValidationError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _choice(value: Any, name: str) -> str:
    if value is True:
        return GRANTED
    if value is False:
        return DENIED
    if isinstance(value, str) and value in CHOICE_STATES:
        return value
    raise ConsentValidationError(f"{name} must be one of {sorted(CHOICE_STATES)} or a boolean")


def _identifier(payload: Mapping[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not _ID.match(value):
        raise ConsentValidationError(f"{name} must be a non-empty identifier (max 256 chars)")
    return value


@dataclass(frozen=True)
class ConsentRecord:
    consent_id: str
    subject_id: str
    source: str
    policy_version: str
    consent_revision: int
    status: str
    purposes: dict[str, str]
    collected_at: datetime
    effective_at: datetime
    vendors: dict[str, str] = field(default_factory=dict)
    jurisdiction: str | None = None
    jurisdiction_policy: str | None = None
    withdrawn_at: datetime | None = None
    expires_at: datetime | None = None
    proof_reference: str | None = None
    collection_context: str | None = None
    schema: str = SCHEMA

    def purpose(self, name: str) -> str:
        """State of one purpose; absent means not collected."""
        return self.purposes.get(name, NOT_COLLECTED)

    def vendor(self, name: str) -> str:
        return self.vendors.get(name, NOT_COLLECTED)

    def with_changes(self, **changes: Any) -> ConsentRecord:
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": self.schema,
            "consent_id": self.consent_id,
            "subject_id": self.subject_id,
            "source": self.source,
            "policy_version": self.policy_version,
            "consent_revision": self.consent_revision,
            "status": self.status,
            "purposes": dict(sorted(self.purposes.items())),
            "vendors": dict(sorted(self.vendors.items())),
            "collected_at": format_time(self.collected_at),
            "effective_at": format_time(self.effective_at),
        }
        for name in (
            "jurisdiction",
            "jurisdiction_policy",
            "proof_reference",
            "collection_context",
        ):
            value = getattr(self, name)
            if value is not None:
                out[name] = value
        for name in ("withdrawn_at", "expires_at"):
            value = getattr(self, name)
            if value is not None:
                out[name] = format_time(value)
        return out

    @classmethod
    def from_dict(
        cls, payload: Mapping[str, Any], taxonomy: Taxonomy = DEFAULT_TAXONOMY
    ) -> ConsentRecord:
        return parse_record(payload, taxonomy)


def parse_record(payload: Any, taxonomy: Taxonomy = DEFAULT_TAXONOMY) -> ConsentRecord:
    """Validate ``payload`` strictly and return a :class:`ConsentRecord`.

    Raises :class:`UnsupportedSchemaError` for a schema this version does not
    understand (so a future ``consent.v2`` is never read as v1) and
    :class:`ConsentValidationError` for anything else that is wrong.
    """
    if not isinstance(payload, Mapping):
        raise ConsentValidationError("consent record must be a JSON object")
    schema = payload.get("schema")
    if schema not in SUPPORTED_SCHEMAS:
        raise UnsupportedSchemaError(
            f"unsupported consent schema {schema!r}; this version reads {sorted(SUPPORTED_SCHEMAS)}"
        )
    unknown = sorted(set(payload) - _FIELDS)
    if unknown:
        raise ConsentValidationError(f"unknown fields in consent record: {unknown}")
    missing = [name for name in _REQUIRED if payload.get(name) in (None, "")]
    if missing:
        raise ConsentValidationError(f"missing required fields: {missing}")

    revision = payload["consent_revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ConsentValidationError("consent_revision must be an integer >= 1")

    status = payload["status"]
    if status not in RECORD_STATUSES:
        raise ConsentValidationError(f"status must be one of {sorted(RECORD_STATUSES)}")

    raw_purposes = payload["purposes"]
    if not isinstance(raw_purposes, Mapping) or not raw_purposes:
        raise ConsentValidationError("purposes must be a non-empty object")
    purposes: dict[str, str] = {}
    for name, value in raw_purposes.items():
        if not taxonomy.knows(name):
            raise ConsentValidationError(
                f"unknown purpose {name!r}; known purposes: {sorted(taxonomy.purposes)}"
            )
        purposes[name] = _choice(value, f"purposes.{name}")

    raw_vendors = payload.get("vendors") or {}
    if not isinstance(raw_vendors, Mapping):
        raise ConsentValidationError("vendors must be an object")
    vendors: dict[str, str] = {}
    for name, value in raw_vendors.items():
        if not isinstance(name, str) or not _KEY.match(name):
            raise ConsentValidationError(f"vendor id {name!r} must be lower_snake_case")
        vendors[name] = _choice(value, f"vendors.{name}")

    collected_at = parse_time(payload["collected_at"], "collected_at")
    effective_at = parse_time(payload["effective_at"], "effective_at")
    if effective_at < collected_at:
        raise ConsentValidationError("effective_at cannot be earlier than collected_at")
    withdrawn_at = (
        parse_time(payload["withdrawn_at"], "withdrawn_at")
        if payload.get("withdrawn_at") is not None
        else None
    )
    expires_at = (
        parse_time(payload["expires_at"], "expires_at")
        if payload.get("expires_at") is not None
        else None
    )
    if status == WITHDRAWN and withdrawn_at is None:
        raise ConsentValidationError("a withdrawn record requires withdrawn_at")
    if status == ACTIVE and withdrawn_at is not None:
        raise ConsentValidationError("an active record cannot carry withdrawn_at")
    if expires_at is not None and expires_at <= effective_at:
        raise ConsentValidationError("expires_at must be later than effective_at")

    jurisdiction = payload.get("jurisdiction")
    if jurisdiction is not None and (
        not isinstance(jurisdiction, str) or not _JURISDICTION.match(jurisdiction)
    ):
        raise ConsentValidationError("jurisdiction must be ISO 3166 (e.g. IN, US-CA)")
    context = payload.get("collection_context")
    if context is not None and context not in _CONTEXTS:
        raise ConsentValidationError(f"collection_context must be one of {sorted(_CONTEXTS)}")
    for name in ("jurisdiction_policy", "proof_reference"):
        value = payload.get(name)
        if value is not None and (not isinstance(value, str) or not value or len(value) > 512):
            raise ConsentValidationError(f"{name} must be a non-empty string (max 512 chars)")
    policy_version = payload["policy_version"]
    if not isinstance(policy_version, str) or len(policy_version) > 64:
        raise ConsentValidationError("policy_version must be a string (max 64 chars)")

    return ConsentRecord(
        consent_id=_identifier(payload, "consent_id"),
        subject_id=_identifier(payload, "subject_id"),
        source=_identifier(payload, "source"),
        policy_version=policy_version,
        consent_revision=revision,
        status=status,
        purposes=purposes,
        vendors=vendors,
        collected_at=collected_at,
        effective_at=effective_at,
        withdrawn_at=withdrawn_at,
        expires_at=expires_at,
        jurisdiction=jurisdiction,
        jurisdiction_policy=payload.get("jurisdiction_policy"),
        proof_reference=payload.get("proof_reference"),
        collection_context=context,
    )
