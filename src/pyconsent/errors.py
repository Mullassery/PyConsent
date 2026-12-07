"""Errors raised by pyconsent."""


class ConsentError(Exception):
    """Base class for pyconsent errors."""


class ConsentValidationError(ConsentError, ValueError):
    """A consent record or event does not match the contract."""


class UnsupportedSchemaError(ConsentValidationError):
    """The payload names a schema version this release does not read."""


class SignatureError(ConsentError):
    """A consent event's signature is missing, malformed, stale or wrong."""
