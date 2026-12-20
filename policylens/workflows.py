"""Inngest durable functions. Thin glue: each step calls RagService, which holds the logic."""

import datetime
import logging
from collections.abc import Callable
from typing import Any

import inngest
from inngest.experimental import ai

from policylens.core.settings import Settings
from policylens.domain.models import Answer, ChunkedDocument, IndexResult, SearchResult
from policylens.services.ingest import INGEST_EVENT
from policylens.services.query import QUERY_EVENT
from policylens.services.rag import RagService, build_messages, extract_answer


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


def build_functions(
    client: inngest.Inngest, rag: Callable[[], RagService], settings: Settings
) -> list[inngest.Function[Any]]:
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
        doc = await ctx.step.run("load-and-chunk", lambda: rag().load(pdf_path, source_id), output_type=ChunkedDocument)
        result = await ctx.step.run("embed-and-upsert", lambda: rag().index(doc), output_type=IndexResult)
        return result.model_dump()

    @client.create_function(fn_id="RAG: Query PDF", trigger=inngest.TriggerEvent(event=QUERY_EVENT))
    async def query_pdf(ctx: inngest.Context):
        data = ctx.event.data
        question = str(data["question"])
        top_k = int(data.get("top_k", 5))
        found = await ctx.step.run("embed-and-search", lambda: rag().search(question, top_k), output_type=SearchResult)
        adapter = ai.openai.Adapter(auth_key=settings.openai_api_key, model=settings.llm_model)
        completion = await ctx.step.ai.infer(
            "llm-answer",
            adapter=adapter,
            body={"max_tokens": 1024, "temperature": 0.2, "messages": build_messages(question, found.contexts)},
        )
        answer = Answer(answer=extract_answer(completion), sources=found.sources, num_contexts=len(found.contexts))
        return answer.model_dump()

    return [ingest_pdf, query_pdf]
