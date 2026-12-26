"""Inngest durable functions. Thin glue: each step calls RagService, which holds the logic."""

import datetime
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import inngest

from policylens.core.settings import Settings
from policylens.domain.errors import ServiceError
from policylens.domain.models import Answer, ChunkedDocument, IndexResult
from policylens.services.ingest import INGEST_EVENT
from policylens.services.jobs import ingest_request, keep_if_owner_exists, run_question
from policylens.services.query import QUERY_EVENT
from policylens.services.rag import RagService
from policylens.services.sessions import SessionService, SweepResult


def build_inngest_client(settings: Settings) -> inngest.Inngest:
    return inngest.Inngest(
        app_id="rag_app",
        logger=logging.getLogger("policylens.inngest"),
        is_production=not settings.inngest_dev,
        signing_key=settings.inngest_signing_key,
        event_key=settings.inngest_event_key,
        api_base_url=settings.inngest_base_url,
        event_api_base_url=settings.inngest_base_url,
        serializer=inngest.PydanticSerializer(),
    )


async def _once[T](operation: Callable[[], Awaitable[T]]) -> T:
    """Adapters already retried with backoff (adapters/resilience.py). A failure that reaches the
    workflow is final, so Inngest must not multiply the retries."""
    try:
        return await operation()
    except ServiceError as exc:
        raise inngest.NonRetriableError(exc.message) from exc


async def _parsed[T](parse: Callable[[Any], T], data: Any) -> T:
    return parse(data)


def build_functions(
    client: inngest.Inngest, rag: Callable[[], RagService], sessions: Callable[[], SessionService]
) -> list[inngest.Function[Any]]:
    @client.create_function(
        fn_id="RAG: Ingest PDF",
        trigger=inngest.TriggerEvent(event=INGEST_EVENT),
        throttle=inngest.Throttle(limit=2, period=datetime.timedelta(minutes=1)),
        # Per document, not per file name: two people's files with the same name are different documents.
        rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.document_id"),
    )
    async def ingest_pdf(ctx: inngest.Context):
        request = await _once(lambda: _parsed(ingest_request, ctx.event.data))
        doc = await ctx.step.run(
            "load-and-chunk",
            lambda: _once(lambda: rag().load(request.pdf_path, request.ref)),
            output_type=ChunkedDocument,
        )
        result = await ctx.step.run(
            "embed-and-upsert",
            lambda: _once(lambda: keep_if_owner_exists(rag(), sessions().is_live_owner, doc)),
            output_type=IndexResult,
        )
        return result.model_dump()

    @client.create_function(fn_id="RAG: Query PDF", trigger=inngest.TriggerEvent(event=QUERY_EVENT))
    async def query_pdf(ctx: inngest.Context):
        data = ctx.event.data
        answer = await ctx.step.run(
            "search-and-answer", lambda: _once(lambda: run_question(rag(), data)), output_type=Answer
        )
        return answer.model_dump()

    # Anonymous data is deleted 7 days after its session started (feature 1.0).
    @client.create_function(fn_id="Sessions: sweep expired", trigger=inngest.TriggerCron(cron="0 * * * *"))
    async def sweep_sessions(ctx: inngest.Context):
        result = await ctx.step.run(
            "purge-expired-sessions", lambda: _once(lambda: sessions().sweep()), output_type=SweepResult
        )
        return result.model_dump()

    return [ingest_pdf, query_pdf, sweep_sessions]
