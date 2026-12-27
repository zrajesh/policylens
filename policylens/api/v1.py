"""HTTP handlers for /api/v1: parse input, call a service, shape the response. No business logic here.

Every route needs a valid anonymous session except the public ones (GET /health, POST /session).
Session routes sit on a router whose route class checks the session first (api/auth.py); handlers
receive it through the `CurrentSession` dependency.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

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
    PolicySummaryOut,
    QueryAccepted,
    QueryRequest,
    RunStatus,
    SessionOut,
    UploadAccepted,
    UploadStartIn,
    UploadTicketOut,
)
from policylens.core.logging import request_id_var
from policylens.domain.models import AnonymousSession, SessionSummary
from policylens.services.policies import CURSOR_MAX, PAGE_DEFAULT, PAGE_MAX, PolicyService, parse_policy_id
from policylens.services.query import QueryService
from policylens.services.sessions import SessionService
from policylens.services.summary import SummaryService
from policylens.services.uploads import RetryService, UploadService, parse_document_id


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


def _add_upload_routes(
    router: APIRouter,
    uploads: UploadService,
    retries: RetryService,
    current: Callable[..., Awaitable[AnonymousSession]],
    ip: Callable[..., str | None],
) -> None:
    CurrentSession = Annotated[AnonymousSession, Depends(current)]
    ClientIp = Annotated[str | None, Depends(ip)]

    # Direct upload (1.9): the API only ever sees the declaration, never the file.
    @router.post("/policies/{policy_id}/documents", response_model=UploadTicketOut, status_code=201)
    async def start_upload(
        policy_id: str, body: UploadStartIn, session: CurrentSession, client: ClientIp
    ) -> UploadTicketOut:
        ticket = await uploads.start(
            session,
            client,
            parse_policy_id(policy_id),
            filename=body.filename,
            size_bytes=body.size_bytes,
            sha256=body.sha256,
            content_type=body.content_type,
            request_id=request_id_var.get(),
        )
        return UploadTicketOut.model_validate(ticket.model_dump())

    @router.post("/documents/{document_id}/complete", response_model=UploadAccepted, status_code=202)
    async def complete_upload(document_id: str, session: CurrentSession) -> UploadAccepted:
        accepted = await uploads.complete(session, parse_document_id(document_id), request_id=request_id_var.get())
        return UploadAccepted.model_validate(accepted.model_dump())

    # Read a document whose ingestion failed again (1.10).
    @router.post("/documents/{document_id}/retry", response_model=UploadAccepted, status_code=202)
    async def retry_document(document_id: str, session: CurrentSession, client: ClientIp) -> UploadAccepted:
        accepted = await retries.retry(session, client, parse_document_id(document_id))
        return UploadAccepted.model_validate(accepted.model_dump())


def build_router(
    health: Callable[[], Awaitable[dict[str, object]]],
    sessions: SessionService,
    uploads: UploadService,
    retries: RetryService,
    queries: QueryService,
    policies: PolicyService,
    summaries: SummaryService,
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

    @private.post("/query", response_model=QueryAccepted, status_code=202)
    async def query(req: QueryRequest, session: CurrentSession, client: ClientIp) -> QueryAccepted:
        accepted = await queries.ask(session, client, req.question, req.top_k, req.conversation_id)
        return QueryAccepted.model_validate(accepted.model_dump())

    @private.get("/runs/{event_id}", response_model=RunStatus)
    async def run_status(event_id: str, session: CurrentSession) -> RunStatus:
        state = await queries.run_state(session, event_id)
        return RunStatus(status=state.status, output=state.output)

    # Upload routes first: the cross-session test calls routes in order, and DELETE /policies/{id} last.
    _add_upload_routes(private, uploads, retries, guard.current, ip)

    # The summary card (1.13): registered before DELETE /policies/{id} for the same reason.
    @private.get("/policies/{policy_id}/summary", response_model=PolicySummaryOut)
    async def get_summary(policy_id: str, session: CurrentSession) -> PolicySummaryOut:
        found = await summaries.summary(session, parse_policy_id(policy_id))
        return PolicySummaryOut.model_validate(found.model_dump())

    _add_policy_routes(private, policies, guard.current)

    router = APIRouter()
    router.include_router(public)
    router.include_router(private)
    return router
