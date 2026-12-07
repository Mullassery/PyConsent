"""pyconsent: the shared consent contract for the Mullassery MarTech stack.

The CMP decides. pyconsent holds a copy of the decision in one canonical
shape, validates it strictly, applies change events in revision order and
answers ``evaluate(record, purpose, destination)`` the same way in every
repository. It never grants consent the record does not grant.
"""

from .audit import ConsentMetrics, audit_entry, subject_ref
from .client import ConsentClient
from .cmp import CmpClient, CmpUnavailable, StaticCmp
from .errors import (
    ConsentError,
    ConsentValidationError,
    SignatureError,
    UnsupportedSchemaError,
)
from .evaluate import (
    ALLOW,
    DENY,
    DROP_DIRECT_IDENTIFIERS,
    OUTCOMES,
    REQUIRE_REVALIDATION,
    RESTRICT,
    UNKNOWN,
    Decision,
    Destination,
    Policy,
    evaluate,
)
from .events import ConsentEvent, parse_event, sign, verify
from .ledger import ApplyResult, ConsentLedger, MemoryStore, SqliteStore
from .record import ConsentRecord, parse_record
from .taxonomy import DEFAULT_TAXONOMY, Taxonomy

__version__ = "0.1.0"

__all__ = [
    "ALLOW",
    "DEFAULT_TAXONOMY",
    "DENY",
    "DROP_DIRECT_IDENTIFIERS",
    "OUTCOMES",
    "REQUIRE_REVALIDATION",
    "RESTRICT",
    "UNKNOWN",
    "ApplyResult",
    "CmpClient",
    "CmpUnavailable",
    "ConsentClient",
    "ConsentError",
    "ConsentEvent",
    "ConsentLedger",
    "ConsentMetrics",
    "ConsentRecord",
    "ConsentValidationError",
    "Decision",
    "Destination",
    "MemoryStore",
    "Policy",
    "SignatureError",
    "SqliteStore",
    "StaticCmp",
    "Taxonomy",
    "UnsupportedSchemaError",
    "__version__",
    "audit_entry",
    "evaluate",
    "parse_event",
    "parse_record",
    "sign",
    "subject_ref",
    "verify",
]
