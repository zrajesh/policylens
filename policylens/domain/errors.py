"""Errors raised by services. The API layer maps each code to an HTTP status."""


class ServiceError(Exception):
    code = "error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class InvalidInput(ServiceError):
    code = "bad_request"


class ValidationFailed(ServiceError):
    """Input that is well formed but not acceptable, answered like a request validation error (422)."""

    code = "validation_error"


class PayloadTooLarge(ServiceError):
    code = "payload_too_large"


class UpstreamUnavailable(ServiceError):
    code = "upstream_error"


class NotFound(ServiceError):
    code = "not_found"


class Unauthenticated(ServiceError):
    """No valid session: missing, unknown, expired or deleted."""

    code = "unauthenticated"

    def __init__(self, message: str = "Your session has ended. Try again to start a new one.") -> None:
        super().__init__(message)


class PolicyLimitReached(ServiceError):
    code = "policy_limit_reached"


class DuplicateDocument(ServiceError):
    code = "duplicate_document"


class IngestionFailed(ServiceError):
    """A document could not be read or indexed. The message is plain and holds no document content."""

    code = "ingestion_failed"


class RateLimited(ServiceError):
    code = "rate_limited"

    def __init__(self, message: str, retry_after_s: int) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s
