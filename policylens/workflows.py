"""Inngest durable functions. Thin glue: each step calls the JobRunner, which holds the logic.

Inngest keeps every event, step output and run output in its own history, which "Delete my data" and
the sweep can't reach, so all of them hold only ids, counts and statuses (services/jobs.py).
"""

import datetime
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import inngest

from policylens.core.settings import Settings
from policylens.domain.errors import ServiceError
from policylens.domain.models import AnswerRef, IndexResult
from policylens.services.jobs import JobRunner
from policylens.services.query import QUERY_EVENT
from policylens.services.sessions import SessionService, SweepResult
from policylens.services.uploads import DOCUMENT_UPLOADED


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


def build_functions(
    client: inngest.Inngest, jobs: Callable[[], JobRunner], sessions: Callable[[], SessionService]
) -> list[inngest.Function[Any]]:
    async def ingestion_failed(ctx: inngest.Context) -> None:
        # inngest/function.failed carries the original event: a run that timed out or crashed must not
        # leave its document scanning, parsing or indexing for good.
        original = ctx.event.data.get("event") if isinstance(ctx.event.data, dict) else None
        data = original.get("data") if isinstance(original, dict) else None
        if isinstance(data, dict):
            await jobs().abandon(data)

    @client.create_function(
        fn_id="RAG: Ingest PDF",
        trigger=inngest.TriggerEvent(event=DOCUMENT_UPLOADED),
        throttle=inngest.Throttle(limit=2, period=datetime.timedelta(minutes=1)),
        # One reading of a document at a time, so two runs never interleave its chunks.
        concurrency=[inngest.Concurrency(limit=1, key="event.data.document_id")],
        # Repeated completes of one upload share a key and are dropped; each Retry has a fresh key (1.10).
        rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.ingest_key"),
        timeouts=inngest.Timeouts(finish=datetime.timedelta(minutes=15)),
        on_failure=ingestion_failed,
    )
    async def ingest_pdf(ctx: inngest.Context):
        data = ctx.event.data
        # One step, so no chunk text is ever memoized as a step output: it returns only a count.
        result = await ctx.step.run(
            "index-document", lambda: _once(lambda: jobs().index(data)), output_type=IndexResult
        )
        return result.model_dump(mode="json")

    @client.create_function(fn_id="RAG: Query PDF", trigger=inngest.TriggerEvent(event=QUERY_EVENT))
    async def query_pdf(ctx: inngest.Context):
        data = ctx.event.data
        answer = await ctx.step.run(
            "answer-question", lambda: _once(lambda: jobs().answer(data)), output_type=AnswerRef
        )
        return answer.model_dump(mode="json")

    # Anonymous data is deleted 7 days after its session started (feature 1.0).
    @client.create_function(fn_id="Sessions: sweep expired", trigger=inngest.TriggerCron(cron="0 * * * *"))
    async def sweep_sessions(ctx: inngest.Context):
        result = await ctx.step.run(
            "purge-expired-sessions", lambda: _once(lambda: sessions().sweep()), output_type=SweepResult
        )
        return result.model_dump()

    return [ingest_pdf, query_pdf, sweep_sessions]
