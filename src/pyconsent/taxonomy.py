"""Purpose taxonomy and the legal basis each purpose relies on.

This is an operational taxonomy for routing decisions, not a legal one. Each
organization should review it with counsel and pass its own
:class:`Taxonomy` where it differs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

CONSENT = "consent"
#: Legal bases other than consent. Processing on these bases is evaluated by
#: the organization's own policy, not by a consent record.
OTHER_BASES = frozenset(
    {
        "contract",
        "legal_obligation",
        "legitimate_interest",
        "vital_interest",
        "public_task",
        "necessary",
    }
)


@dataclass(frozen=True)
class Taxonomy:
    """Known purposes and the legal basis each one is processed under."""

    legal_basis: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for purpose, basis in self.legal_basis.items():
            if basis != CONSENT and basis not in OTHER_BASES:
                raise ValueError(f"unknown legal basis {basis!r} for purpose {purpose!r}")

    @property
    def purposes(self) -> frozenset[str]:
        return frozenset(self.legal_basis)

    def knows(self, purpose: object) -> bool:
        return isinstance(purpose, str) and purpose in self.legal_basis

    def basis(self, purpose: str) -> str:
        return self.legal_basis[purpose]

    def with_basis(self, overrides: Mapping[str, str]) -> Taxonomy:
        merged: dict[str, str] = dict(self.legal_basis)
        merged.update(overrides)
        return Taxonomy(merged)


DEFAULT_TAXONOMY = Taxonomy(
    {
        "essential": "necessary",
        "analytics": CONSENT,
        "personalization": CONSENT,
        "advertising": CONSENT,
        "sale_sharing": CONSENT,
        "marketing_email": CONSENT,
        "marketing_calls": CONSENT,
        "transactional": "contract",
    }
)
