"""Errors raised by services. The API layer maps each code to an HTTP status."""


class ServiceError(Exception):
    code = "error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class InvalidInput(ServiceError):
    code = "bad_request"


class PayloadTooLarge(ServiceError):
    code = "payload_too_large"


class UpstreamUnavailable(ServiceError):
    code = "upstream_error"


class NotFound(ServiceError):
    code = "not_found"


class Unauthenticated(ServiceError):
    """No valid session: missing, unknown, expired or deleted."""

    code = "unauthenticated"

    def __init__(self, message: str = "Your session has ended. Reload the page to start a new one.") -> None:
        super().__init__(message)


class PolicyLimitReached(ServiceError):
    code = "policy_limit_reached"


class RateLimited(ServiceError):
    code = "rate_limited"

    def __init__(self, message: str, retry_after_s: int) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s
