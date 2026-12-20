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
