"""Request-id middleware: reuse a sane incoming X-Request-ID or mint one; echo it on every response."""

import logging
import re
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from policylens.core.errors import envelope, internal_error_response
from policylens.core.logging import request_id_var

log = logging.getLogger("policylens.request")
_SAFE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if _SAFE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:  # last line of defence: standard envelope, no stack trace
                log.error("unhandled error", extra={"error_type": type(exc).__name__}, exc_info=exc)
                status = 500
                await internal_error_response()(scope, receive, send_wrapper)
        finally:
            log.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                },
            )
            request_id_var.reset(token)


UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
REQUESTED_WITH = b"policylens"


class RequireRequestedWith:
    """CSRF defence for the cookie session: unsafe requests under the API prefix must carry
    `X-Requested-With: policylens`. A cross-site form can't send that header, and a cross-site script
    can't either without a CORS preflight, which this API never grants. Refused with 403."""

    def __init__(self, app: ASGIApp, prefix: str = "/api/v1") -> None:
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in UNSAFE_METHODS
            and (scope["path"] == self.prefix or scope["path"].startswith(f"{self.prefix}/"))
            and dict(scope["headers"]).get(b"x-requested-with", b"").strip().lower() != REQUESTED_WITH
        ):
            response = envelope("forbidden", "This request is missing a required header.", 403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
