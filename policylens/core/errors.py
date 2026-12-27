"""One error envelope for every failure: {"error": {code, message, request_id}}. Never a stack trace."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from policylens.core.logging import request_id_var
from policylens.domain.errors import RateLimited, ServiceError

_CODES = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_error",
    503: "unavailable",
}
_STATUS = {code: status for status, code in _CODES.items()} | {
    "policy_limit_reached": 409,
    "duplicate_document": 409,
    "upload_missing": 409,
    "upload_closed": 409,
    "not_retryable": 409,
    "file_too_large": 413,
    "not_a_pdf": 422,
    "size_mismatch": 422,
    "hash_mismatch": 422,
    "ingestion_failed": 422,
}


def envelope(code: str, message: str, status: int, details: Any = None) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message, "request_id": request_id_var.get()}
    if details is not None:
        error["details"] = details
    response = JSONResponse({"error": error}, status_code=status)
    if rid := request_id_var.get():
        response.headers["X-Request-ID"] = rid
    return response


def _field(error: Any) -> str:
    if error.get("type") == "json_invalid":
        return "body"
    loc = [str(part) for part in error.get("loc", ())]
    return ".".join(loc[1:]) or (loc[0] if loc else "body")


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return envelope(_CODES.get(exc.status_code, "error"), str(exc.detail), exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [{"field": _field(e), "message": e.get("msg", "")} for e in exc.errors()]
        return envelope("validation_error", "The request is not valid.", 422, fields)

    @app.exception_handler(ServiceError)
    async def _service(_: Request, exc: ServiceError) -> JSONResponse:
        response = envelope(exc.code, exc.message, _STATUS.get(exc.code, 400), exc.details)
        if isinstance(exc, RateLimited):
            response.headers["Retry-After"] = str(exc.retry_after_s)
        return response


def internal_error_response() -> JSONResponse:
    """Used by the request middleware for errors nothing else handled."""
    return envelope("internal_error", "Something went wrong on our side.", 500)
