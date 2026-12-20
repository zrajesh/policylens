"""One error envelope for every failure: {"error": {code, message, request_id}}. Never a stack trace."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from policylens.core.logging import request_id_var

_CODES = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    413: "payload_too_large",
    429: "rate_limited",
    502: "upstream_error",
}


def envelope(code: str, message: str, status: int, details: Any = None) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message, "request_id": request_id_var.get()}
    if details is not None:
        error["details"] = details
    response = JSONResponse({"error": error}, status_code=status)
    if rid := request_id_var.get():
        response.headers["X-Request-ID"] = rid
    return response


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _CODES.get(exc.status_code, "error")
        return envelope(code, str(exc.detail), exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        return envelope("validation_error", "The request is not valid.", 422, fields)


def internal_error_response() -> JSONResponse:
    """Used by the request middleware for errors nothing else handled."""
    return envelope("internal_error", "Something went wrong on our side.", 500)
