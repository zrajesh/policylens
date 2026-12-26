"""The session requirement for /api/v1: the session cookie, how routes check it, and the caller's IP."""

from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute

from policylens.domain.models import AnonymousSession
from policylens.services.sessions import SESSION_TTL, SessionService

SESSION_COOKIE = "pl_session"
COOKIE_PATH = "/api"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        path=COOKIE_PATH,
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path=COOKIE_PATH, secure=True, httponly=True, samesite="lax")


def client_ip(request: Request, trust_proxy: bool) -> str | None:
    """The caller's address: the last X-Forwarded-For entry (added by our own proxy) when TRUST_PROXY=1."""
    if trust_proxy and (forwarded := request.headers.get("x-forwarded-for")):
        return forwarded.split(",")[-1].strip() or None
    return request.client.host if request.client else None


@dataclass(frozen=True)
class SessionGuard:
    """`route_class` authenticates before FastAPI reads the body, so an anonymous caller gets 401 at
    once and can't make the server spool an upload; `current` hands handlers the session."""

    route_class: type[APIRoute]
    current: Callable[[Request], Awaitable[AnonymousSession]]


def session_guard(sessions: SessionService) -> SessionGuard:
    async def authenticate(request: Request) -> AnonymousSession:
        session = await sessions.authenticate(request.cookies.get(SESSION_COOKIE))
        request.state.session = session
        return session

    async def current(request: Request) -> AnonymousSession:
        session = getattr(request.state, "session", None)
        return session if isinstance(session, AnonymousSession) else await authenticate(request)

    class SessionRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
            handler = super().get_route_handler()

            async def guarded(request: Request) -> Response:
                await authenticate(request)
                return await handler(request)

            return guarded

    return SessionGuard(route_class=SessionRoute, current=current)
