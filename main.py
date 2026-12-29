"""Application entry point and composition root: the only place concrete implementations are chosen."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import inngest.fast_api
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from policylens.adapters.jobs import InngestJobQueue, SimulatedJobQueue
from policylens.adapters.probes import DatabaseProbe, HttpProbe
from policylens.adapters.providers.storage import SimulatedStorage
from policylens.adapters.ratelimit import RedisRateLimiter
from policylens.adapters.registry import Providers, build_providers
from policylens.api import sim_storage
from policylens.api.v1 import build_router
from policylens.core.errors import install_error_handlers
from policylens.core.logging import configure_logging
from policylens.core.middleware import RequestIdMiddleware, RequireRequestedWith
from policylens.core.settings import Settings, get_settings
from policylens.db.engine import create_engine, session_factory
from policylens.domain.ports import JobQueue, ObjectStorage, Probe, VectorStore
from policylens.repositories.resources import (
    SqlConversationRepository,
    SqlDocumentRepository,
    SqlDocumentRetries,
    SqlDocumentStatuses,
    SqlDocumentUploads,
    SqlPolicyFields,
    SqlPolicyLibrary,
)
from policylens.repositories.sessions import SqlSessionStore
from policylens.repositories.vectors import QdrantVectorStore
from policylens.services.answers import AnswerService
from policylens.services.conversations import ConversationService
from policylens.services.documents import DocumentFileService
from policylens.services.health import check_health
from policylens.services.ingestion import Ingestor
from policylens.services.jobs import JobRunner
from policylens.services.limits import Limits, UsageLimits
from policylens.services.policies import PolicyService
from policylens.services.query import QUERY_EVENT, QueryService
from policylens.services.rag import RagService
from policylens.services.safety_classifier import SAFETY_TIMEOUT_S, LLMSafetyClassifier
from policylens.services.sessions import SessionService
from policylens.services.statuses import DocumentStatusService
from policylens.services.summary import SummaryService
from policylens.services.uploads import DOCUMENT_UPLOADED, RetryService, UploadService
from policylens.workflows import build_functions, build_inngest_client


def build_rag_service(
    providers: Providers, store: VectorStore, safety_timeout_s: float = SAFETY_TIMEOUT_S
) -> RagService:
    return RagService(providers.embeddings, store, providers.llm, LLMSafetyClassifier(providers.llm, safety_timeout_s))


def build_ingestor(providers: Providers, store: VectorStore) -> Ingestor:
    # Whole documents are embedded under the background budget, not the request path's.
    return Ingestor(providers.malware, providers.parser, providers.bulk_embeddings, store)


def build_job_runner(
    providers: Providers,
    store: VectorStore,
    db: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    safety_timeout_s: float = SAFETY_TIMEOUT_S,
) -> JobRunner:
    return JobRunner(
        build_rag_service(providers, store, safety_timeout_s),
        build_ingestor(providers, store),
        SqlDocumentRepository(db),
        SqlConversationRepository(db),
        storage,
        SqlPolicyFields(db),
    )


def create_app(settings: Settings) -> FastAPI:
    configure_logging(settings.log_level)
    settings.validate()
    providers = build_providers(settings)
    logging.getLogger("policylens.providers").info("providers selected", extra={"providers": providers.describe()})

    engine = create_engine(settings)
    db = session_factory(engine)
    storage = providers.storage
    vectors = QdrantVectorStore(settings.qdrant_url, settings.qdrant_collection, settings.embed_dim)
    limiter = RedisRateLimiter(settings.redis_url, settings.redis_timeout_s)
    limits = UsageLimits(limiter, Limits(**vars(settings.rate_limits)))
    sessions = SessionService(
        SqlSessionStore(db), storage, vectors, limiter, limits, policy_limit=settings.session_policy_limit
    )
    conversations = SqlConversationRepository(db)
    runner: JobRunner | None = None

    def jobs() -> JobRunner:
        # Built on first use, so startup stays fast.
        nonlocal runner
        if runner is None:
            runner = build_job_runner(providers, vectors, db, storage, settings.safety_timeout_s)
        return runner

    client = build_inngest_client(settings)
    queue: JobQueue
    if settings.jobs_provider == "simulator":
        queue = SimulatedJobQueue(
            {
                DOCUMENT_UPLOADED: lambda data: jobs().index(data),
                QUERY_EVENT: lambda data: jobs().answer(data),
            }
        )
    else:
        queue = InngestJobQueue(client, settings.inngest_api_base)
    uploads = UploadService(
        SqlDocumentUploads(db), storage, queue, limits, settings.max_upload_bytes, settings.session_policy_limit
    )
    retries = RetryService(SqlDocumentRetries(db), queue, limits, settings.session_policy_limit)
    queries = QueryService(queue, limits, conversations)
    summaries = SummaryService(SqlPolicyFields(db))
    policies = PolicyService(SqlPolicyLibrary(db), storage, vectors, settings.session_policy_limit)
    answers = AnswerService(
        conversations,
        SqlDocumentRepository(db),
        providers.embeddings,
        vectors,
        providers.llm,
        limits,
        LLMSafetyClassifier(providers.llm, settings.safety_timeout_s),
    )
    history = ConversationService(conversations)
    files = DocumentFileService(SqlDocumentRepository(db), storage)
    statuses = DocumentStatusService(
        SqlDocumentStatuses(db), poll_s=settings.status_poll_s, max_s=settings.status_stream_max_s
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await limiter.close()
        await engine.dispose()

    app = FastAPI(title="PolicyLens", lifespan=lifespan)
    app.state.providers = providers
    # The sweep job and tests reach the session service and the job queue here.
    app.state.sessions = sessions
    app.state.jobs = queue
    app.add_middleware(RequireRequestedWith)
    app.add_middleware(RequestIdMiddleware)  # outermost, so every response (even a 403) carries a request id
    install_error_handlers(app)
    probes: dict[str, Probe] = {
        "database": DatabaseProbe(settings.database_url, settings.health_timeout_s),
        "qdrant": HttpProbe(f"{settings.qdrant_url}/readyz", settings.health_timeout_s),
        "inngest": HttpProbe(settings.inngest_api_base.removesuffix("/v1"), settings.health_timeout_s),
    }
    health = partial(check_health, settings.service_name, probes)
    app.include_router(
        build_router(
            health,
            sessions,
            uploads,
            retries,
            queries,
            policies,
            summaries,
            statuses,
            answers,
            history,
            files,
            settings.trust_proxy,
        ),
        prefix="/api/v1",
    )
    if isinstance(storage, SimulatedStorage):
        # Stands in for R2 locally; the API itself never receives a file (1.9).
        app.include_router(
            sim_storage.build_sim_storage_router(storage, sim_storage.object_cap(settings.max_upload_bytes)),
            prefix=sim_storage.PREFIX,
        )
    inngest.fast_api.serve(app, client, build_functions(client, jobs, lambda: sessions))
    return app


app = create_app(get_settings())
