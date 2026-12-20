"""HTTP handlers for /api/v1: parse input, call a service, shape the response. No business logic here."""

from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, UploadFile

from policylens.api.schemas import EventAccepted, QueryRequest, RunStatus
from policylens.services.ingest import IngestService
from policylens.services.query import QueryService

READ_SIZE = 1024 * 1024


async def _stream(file: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await file.read(READ_SIZE):
        yield chunk


def build_router(
    health: Callable[[], Awaitable[dict[str, object]]], ingest: IngestService, queries: QueryService
) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def get_health() -> dict[str, object]:
        return await health()

    @router.post("/upload", response_model=EventAccepted, status_code=202)
    async def upload_pdf(file: UploadFile) -> EventAccepted:
        return EventAccepted(event_id=await ingest.submit(file.filename, _stream(file)))

    @router.post("/query", response_model=EventAccepted, status_code=202)
    async def query(req: QueryRequest) -> EventAccepted:
        return EventAccepted(event_id=await queries.ask(req.question, req.top_k))

    @router.get("/runs/{event_id}", response_model=RunStatus)
    async def run_status(event_id: str) -> RunStatus:
        state = await queries.run_state(event_id)
        return RunStatus(status=state.status, output=state.output)

    return router
