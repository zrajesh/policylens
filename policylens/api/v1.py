"""HTTP handlers for /api/v1: parse input, call a service, shape the response. No business logic here.

Every route needs a valid anonymous session except the public ones (GET /health, POST /session).
Session routes sit on a router whose route class checks the session first (api/auth.py); handlers
receive it through the `CurrentSession` dependency.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile

from policylens.api.auth import (
    SESSION_COOKIE,
    clear_session_cookie,
    client_ip,
    session_guard,
    set_session_cookie,
)
from policylens.api.schemas import (
    PolicyNameIn,
    PolicyOut,
    PolicyPageOut,
    QueryAccepted,
    QueryRequest,
    RunStatus,
    SessionOut,
    UploadAccepted,
)
from policylens.core.logging import request_id_var
from policylens.domain.models import AnonymousSession, SessionSummary
from policylens.services.ingest import IngestService
from policylens.services.policies import CURSOR_MAX, PAGE_DEFAULT, PAGE_MAX, PolicyService, parse_policy_id
from policylens.services.query import QueryService
from policylens.services.sessions import SessionService

READ_SIZE = 1024 * 1024


async def _stream(file: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await file.read(READ_SIZE):
        yield chunk


def _out(summary: SessionSummary) -> SessionOut:
    return SessionOut.model_validate(summary.model_dump())


def _add_policy_routes(
    router: APIRouter, policies: PolicyService, current: Callable[..., Awaitable[AnonymousSession]]
) -> None:
    CurrentSession = Annotated[AnonymousSession, Depends(current)]

    @router.get("/policies", response_model=PolicyPageOut)
    async def list_policies(
        session: CurrentSession,
        cursor: Annotated[str | None, Query(min_length=1, max_length=CURSOR_MAX)] = None,
        limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = PAGE_DEFAULT,
    ) -> PolicyPageOut:
        page = await policies.list(session, cursor, limit)
        return PolicyPageOut.model_validate(page.model_dump())

    @router.post("/policies", response_model=PolicyOut, status_code=201)
    async def create_policy(body: PolicyNameIn, session: CurrentSession) -> PolicyOut:
        created = await policies.create(session, body.name, request_id_var.get())
        return PolicyOut.model_validate(created.model_dump())

    # The id is read as text, so a malformed id is the same 404 as an unknown one.
    @router.get("/policies/{policy_id}", response_model=PolicyOut)
    async def get_policy(policy_id: str, session: CurrentSession) -> PolicyOut:
        found = await policies.get(session, parse_policy_id(policy_id))
        return PolicyOut.model_validate(found.model_dump())

    @router.patch("/policies/{policy_id}", response_model=PolicyOut)
    async def rename_policy(policy_id: str, body: PolicyNameIn, session: CurrentSession) -> PolicyOut:
        renamed = await policies.rename(session, parse_policy_id(policy_id), body.name, request_id_var.get())
        return PolicyOut.model_validate(renamed.model_dump())

    # Registered after the other /policies/{policy_id} routes, which the cross-session test calls first.
    @router.delete("/policies/{policy_id}", status_code=204)
    async def delete_policy(policy_id: str, session: CurrentSession) -> Response:
        await policies.delete(session, parse_policy_id(policy_id), request_id_var.get())
        return Response(status_code=204)


def build_router(
    health: Callable[[], Awaitable[dict[str, object]]],
    sessions: SessionService,
    ingest: IngestService,
    queries: QueryService,
    policies: PolicyService,
    trust_proxy: bool = False,
) -> APIRouter:
    guard = session_guard(sessions)
    CurrentSession = Annotated[AnonymousSession, Depends(guard.current)]

    def ip(request: Request) -> str | None:
        return client_ip(request, trust_proxy)

    ClientIp = Annotated[str | None, Depends(ip)]

    public = APIRouter()

    @public.get("/health")
    async def get_health() -> dict[str, object]:
        return await health()

    @public.post("/session", response_model=SessionOut, responses={201: {"model": SessionOut}})
    async def start_session(request: Request, response: Response, client: ClientIp) -> SessionOut:
        started = await sessions.start(request.cookies.get(SESSION_COOKIE), client)
        if started.token is not None:
            set_session_cookie(response, started.token)
            response.status_code = 201
        return _out(await sessions.summary(started.session))

    private = APIRouter(route_class=guard.route_class, dependencies=[Depends(guard.current)])

    @private.get("/session", response_model=SessionOut)
    async def get_session(session: CurrentSession) -> SessionOut:
        return _out(await sessions.summary(session))

    @private.delete("/session", status_code=204)
    async def delete_my_data(session: CurrentSession) -> Response:
        await sessions.end(session)
        response = Response(status_code=204)
        clear_session_cookie(response)
        return response

    @private.post("/upload", response_model=UploadAccepted, status_code=202)
    async def upload_pdf(file: UploadFile, session: CurrentSession, client: ClientIp) -> UploadAccepted:
        accepted = await ingest.submit(session, client, file.filename, _stream(file), request_id=request_id_var.get())
        return UploadAccepted.model_validate(accepted.model_dump())

    @private.post("/query", response_model=QueryAccepted, status_code=202)
    async def query(req: QueryRequest, session: CurrentSession, client: ClientIp) -> QueryAccepted:
        accepted = await queries.ask(session, client, req.question, req.top_k, req.conversation_id)
        return QueryAccepted.model_validate(accepted.model_dump())

    @private.get("/runs/{event_id}", response_model=RunStatus)
    async def run_status(event_id: str, session: CurrentSession) -> RunStatus:
        state = await queries.run_state(session, event_id)
        return RunStatus(status=state.status, output=state.output)

    _add_policy_routes(private, policies, guard.current)

    router = APIRouter()
    router.include_router(public)
    router.include_router(private)
    return router
