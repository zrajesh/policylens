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
from policylens.services.query import QUERY_EVENT
from policylens.services.rag import RagService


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


def build_functions(client: inngest.Inngest, rag: Callable[[], RagService]) -> list[inngest.Function[Any]]:
    @client.create_function(
        fn_id="RAG: Ingest PDF",
        trigger=inngest.TriggerEvent(event=INGEST_EVENT),
        throttle=inngest.Throttle(limit=2, period=datetime.timedelta(minutes=1)),
        rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.source_id"),
    )
    async def ingest_pdf(ctx: inngest.Context):
        data = ctx.event.data
        pdf_path = str(data["pdf_path"])
        source_id = str(data.get("source_id") or pdf_path)
        doc = await ctx.step.run(
            "load-and-chunk", lambda: _once(lambda: rag().load(pdf_path, source_id)), output_type=ChunkedDocument
        )
        result = await ctx.step.run(
            "embed-and-upsert", lambda: _once(lambda: rag().index(doc)), output_type=IndexResult
        )
        return result.model_dump()

    @client.create_function(fn_id="RAG: Query PDF", trigger=inngest.TriggerEvent(event=QUERY_EVENT))
    async def query_pdf(ctx: inngest.Context):
        data = ctx.event.data
        question = str(data["question"])
        top_k = int(data.get("top_k", 5))
        answer = await ctx.step.run(
            "search-and-answer", lambda: _once(lambda: rag().ask(question, top_k)), output_type=Answer
        )
        return answer.model_dump()

    return [ingest_pdf, query_pdf]
