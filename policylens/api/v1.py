"""HTTP handlers for /api/v1: parse input, call a service, shape the response. No business logic here.

Every route needs a valid anonymous session except the public ones (GET /health, POST /session).
Session routes sit on a router whose route class checks the session first (api/auth.py); handlers
receive it through the `CurrentSession` dependency.
"""

import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse

from policylens.api.auth import (
    SESSION_COOKIE,
    clear_session_cookie,
    client_ip,
    session_guard,
    set_session_cookie,
)
from policylens.api.schemas import (
    AskIn,
    ConversationIn,
    ConversationOut,
    ConversationPageOut,
    ConversationSummaryOut,
    DocumentFileOut,
    DocumentListOut,
    MessagePageOut,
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
from policylens.domain.errors import NotFound, Unauthenticated
from policylens.domain.models import AnonymousSession, SessionSummary
from policylens.services.answers import (
    CONVERSATION_NOT_FOUND,
    AnswerEvent,
    AnswerService,
    Done,
    Final,
    Help,
    Status,
    Token,
)
from policylens.services.conversations import CONVERSATIONS_DEFAULT, MESSAGES_DEFAULT, ConversationService
from policylens.services.documents import DocumentFileService
from policylens.services.policies import CURSOR_MAX, PAGE_DEFAULT, PAGE_MAX, PolicyService, parse_policy_id
from policylens.services.query import QueryService
from policylens.services.sessions import SessionService
from policylens.services.statuses import RECONNECT_MS, DocumentStatusService, Snapshot
from policylens.services.summary import SummaryService
from policylens.services.uploads import RetryService, UploadService, parse_document_id


def parse_conversation_id(raw: str) -> uuid.UUID:
    """A malformed id is the same 404 as an unknown one."""
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise NotFound(CONVERSATION_NOT_FOUND) from None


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


def _add_status_routes(
    router: APIRouter,
    statuses: DocumentStatusService,
    sessions: SessionService,
    current: Callable[..., Awaitable[AnonymousSession]],
) -> None:
    CurrentSession = Annotated[AnonymousSession, Depends(current)]

    # Processing status (1.11): the library, and the same list live over server-sent events.
    @router.get("/documents", response_model=DocumentListOut)
    async def list_documents(session: CurrentSession) -> DocumentListOut:
        found = await statuses.list(session)
        return DocumentListOut.model_validate(found.model_dump())

    @router.get("/documents/events", response_class=StreamingResponse)
    async def document_events(request: Request, session: CurrentSession) -> StreamingResponse:
        token = request.cookies.get(SESSION_COOKIE)

        async def still_live() -> bool:
            try:
                found = await sessions.authenticate(token)
            except Unauthenticated:
                return False
            return found.id == session.id

        async def body() -> AsyncIterator[str]:
            yield f"retry: {RECONNECT_MS}\n\n"
            async for item in statuses.stream(session, still_live):
                if isinstance(item, Snapshot):
                    data = DocumentListOut.model_validate(item.documents.model_dump()).model_dump_json()
                    yield f"event: documents\ndata: {data}\n\n"
                else:
                    yield ": keep-alive\n\n"

        # no-store: never cached; X-Accel-Buffering: a proxy passes each event on at once.
        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        return StreamingResponse(body(), media_type="text/event-stream", headers=headers)


def _add_document_file_route(
    router: APIRouter, files: DocumentFileService, current: Callable[..., Awaitable[AnonymousSession]]
) -> None:
    CurrentSession = Annotated[AnonymousSession, Depends(current)]

    # The document viewer's file (1.18): a short-lived signed link, never the bytes.
    @router.get("/documents/{document_id}/file", response_model=DocumentFileOut)
    async def document_file(document_id: str, session: CurrentSession, response: Response) -> DocumentFileOut:
        link = await files.file_link(session, parse_document_id(document_id))
        response.headers["Cache-Control"] = "no-store"
        return DocumentFileOut.model_validate(link.model_dump())


def _sse(name: str, data: str) -> str:
    return f"event: {name}\ndata: {data}\n\n"


def _answer_frame(event: AnswerEvent) -> str:
    if isinstance(event, Status):
        return _sse("status", json.dumps({"stage": event.stage, "sections": list(event.sections)}))
    if isinstance(event, Token):
        return _sse("token", json.dumps({"text": event.text}))
    if isinstance(event, Final):
        message_id = str(event.message_id) if event.message_id else None
        return _sse("answer", json.dumps({"message_id": message_id, "answer": event.answer.model_dump(mode="json")}))
    if isinstance(event, Done):
        message_id = str(event.message_id) if event.message_id else None
        return _sse(
            "done", json.dumps({"message_id": message_id, "ttft_ms": event.ttft_ms, "total_ms": event.total_ms})
        )
    if isinstance(event, Help):
        return _sse("help", "{}")
    return _sse("error", json.dumps({"code": event.code, "message": event.message, "alert": event.alert}))


def _add_answer_routes(
    router: APIRouter,
    answers: AnswerService,
    history: ConversationService,
    current: Callable[..., Awaitable[AnonymousSession]],
    ip: Callable[..., str | None],
) -> None:
    CurrentSession = Annotated[AnonymousSession, Depends(current)]
    ClientIp = Annotated[str | None, Depends(ip)]

    @router.post("/conversations", response_model=ConversationOut, status_code=201)
    async def start_conversation(body: ConversationIn, session: CurrentSession) -> ConversationOut:
        made = await answers.start_conversation(session, body.policy_id)
        return ConversationOut.model_validate(made.model_dump())

    @router.get("/conversations", response_model=ConversationPageOut)
    async def list_conversations(
        session: CurrentSession,
        policy_id: Annotated[str | None, Query(max_length=64)] = None,
        cursor: Annotated[str | None, Query(min_length=1, max_length=CURSOR_MAX)] = None,
        limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = CONVERSATIONS_DEFAULT,
    ) -> ConversationPageOut:
        about = parse_policy_id(policy_id) if policy_id is not None else None
        page = await history.list(session, about, cursor, limit)
        return ConversationPageOut.model_validate(page.model_dump())

    @router.get("/conversations/{conversation_id}", response_model=ConversationSummaryOut)
    async def get_conversation(conversation_id: str, session: CurrentSession) -> ConversationSummaryOut:
        found = await history.get(session, parse_conversation_id(conversation_id))
        return ConversationSummaryOut.model_validate(found.model_dump())

    @router.get("/conversations/{conversation_id}/messages", response_model=MessagePageOut)
    async def conversation_history(
        conversation_id: str,
        session: CurrentSession,
        cursor: Annotated[str | None, Query(min_length=1, max_length=CURSOR_MAX)] = None,
        limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = MESSAGES_DEFAULT,
    ) -> MessagePageOut:
        page = await history.history(session, parse_conversation_id(conversation_id), cursor, limit)
        return MessagePageOut.model_validate(page.model_dump())

    # Ask (1.15): refusals (401, 404, 422, 429) come before the stream; after that, events only.
    @router.post("/conversations/{conversation_id}/messages", response_class=StreamingResponse)
    async def ask(conversation_id: str, body: AskIn, session: CurrentSession, client: ClientIp) -> StreamingResponse:
        prepared = await answers.prepare(session, client, parse_conversation_id(conversation_id), body.question)

        async def frames() -> AsyncIterator[str]:
            async for event in answers.run(prepared):
                yield _answer_frame(event)

        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        return StreamingResponse(frames(), media_type="text/event-stream", headers=headers)


def build_router(
    health: Callable[[], Awaitable[dict[str, object]]],
    sessions: SessionService,
    uploads: UploadService,
    retries: RetryService,
    queries: QueryService,
    policies: PolicyService,
    summaries: SummaryService,
    statuses: DocumentStatusService,
    answers: AnswerService,
    history: ConversationService,
    files: DocumentFileService,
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

    _add_status_routes(private, statuses, sessions, guard.current)

    _add_document_file_route(private, files, guard.current)

    _add_answer_routes(private, answers, history, guard.current, ip)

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
