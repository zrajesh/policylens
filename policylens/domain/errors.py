"""Errors raised by services. The API layer maps each code to an HTTP status."""


class ServiceError(Exception):
    code = "error"

    def __init__(self, message: str, details: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        # Ids only, shown to the caller next to the message (never content or names).
        self.details = details


class InvalidInput(ServiceError):
    code = "bad_request"


class ValidationFailed(ServiceError):
    """Input that is well formed but not acceptable, answered like a request validation error (422)."""

    code = "validation_error"


class PayloadTooLarge(ServiceError):
    code = "payload_too_large"

    def __init__(self, message: str, size: int | None = None) -> None:
        super().__init__(message)
        self.size = size  # the whole object's size, when known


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


LINK_EXPIRED_MESSAGE = "The upload link expired before the file arrived. Add the file again."
DUPLICATE_MESSAGE = "You've already added this file. Ask about it on the Ask page, or add a different file."


class DuplicateDocument(ServiceError):
    code = "duplicate_document"

    @classmethod
    def of(cls, policy_id: object, document_id: object) -> "DuplicateDocument":
        """Reported with where the file already is (ids only)."""
        return cls(DUPLICATE_MESSAGE, {"policy_id": str(policy_id), "document_id": str(document_id)})


class UploadRejected(ServiceError):
    """An upload that is not acceptable: the message says why in plain words."""


class NotAPdf(UploadRejected):
    code = "not_a_pdf"


class FileTooLarge(UploadRejected):
    code = "file_too_large"


class SizeMismatch(UploadRejected):
    code = "size_mismatch"


class HashMismatch(UploadRejected):
    code = "hash_mismatch"


class UploadMissing(ServiceError):
    """Complete was called before the file reached storage."""

    code = "upload_missing"


class UploadClosed(ServiceError):
    """Complete was called for a document that was already checked."""

    code = "upload_closed"


class IngestionFailed(ServiceError):
    """A document could not be read or indexed. The message is plain and holds no document content.
    `reason` is stored with the document (unsafe, parse_failed, unreadable, index_failed); only an unsafe
    file can't be retried."""

    code = "ingestion_failed"

    def __init__(self, message: str, reason: str = "index_failed") -> None:
        super().__init__(message)
        self.reason = reason

    @property
    def retryable(self) -> bool:
        return self.reason != "unsafe"


class NotRetryable(ServiceError):
    """Retry was asked for a document that can't be read again (an unsafe file, or an upload that
    never completed)."""

    code = "not_retryable"


class RateLimited(ServiceError):
    code = "rate_limited"

    def __init__(self, message: str, retry_after_s: int) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s
