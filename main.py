"""Application entry point and composition root: the only place concrete implementations are chosen."""

import logging
from functools import partial

import inngest.fast_api
from fastapi import FastAPI

from policylens.adapters.documents import ParsedChunker
from policylens.adapters.jobs import InngestJobQueue
from policylens.adapters.probes import DatabaseProbe, HttpProbe
from policylens.adapters.registry import Providers, build_providers
from policylens.api.v1 import build_router
from policylens.core.errors import install_error_handlers
from policylens.core.logging import configure_logging
from policylens.core.middleware import RequestIdMiddleware
from policylens.core.settings import Settings, get_settings
from policylens.domain.ports import Probe, VectorStore
from policylens.repositories.uploads import LocalUploadStore
from policylens.repositories.vectors import QdrantVectorStore
from policylens.services.health import check_health
from policylens.services.ingest import IngestService
from policylens.services.query import QueryService
from policylens.services.rag import RagService
from policylens.workflows import build_functions, build_inngest_client


def build_rag_service(providers: Providers, store: VectorStore) -> RagService:
    return RagService(
        ParsedChunker(providers.parser),
        providers.embeddings,
        store,
        providers.llm,
        index_embedder=providers.bulk_embeddings,
    )


def create_app(settings: Settings) -> FastAPI:
    configure_logging(settings.log_level)
    settings.validate()
    providers = build_providers(settings)
    logging.getLogger("policylens.providers").info("providers selected", extra={"providers": providers.describe()})

    client = build_inngest_client(settings)
    queue = InngestJobQueue(client, settings.inngest_api_base)
    ingest = IngestService(LocalUploadStore(settings.upload_dir), queue, settings.max_upload_bytes)
    queries = QueryService(queue)

    rag_service: RagService | None = None

    def rag() -> RagService:
        nonlocal rag_service
        if rag_service is None:
            rag_service = build_rag_service(
                providers, QdrantVectorStore(settings.qdrant_url, settings.qdrant_collection, settings.embed_dim)
            )
        return rag_service

    app = FastAPI(title="PolicyLens")
    app.state.providers = providers
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)
    probes: dict[str, Probe] = {
        "database": DatabaseProbe(settings.database_url, settings.health_timeout_s),
        "qdrant": HttpProbe(f"{settings.qdrant_url}/readyz", settings.health_timeout_s),
        "inngest": HttpProbe(settings.inngest_api_base.removesuffix("/v1"), settings.health_timeout_s),
    }
    health = partial(check_health, settings.service_name, probes)
    app.include_router(build_router(health, ingest, queries), prefix="/api/v1")
    inngest.fast_api.serve(app, client, build_functions(client, rag))
    return app


app = create_app(get_settings())
