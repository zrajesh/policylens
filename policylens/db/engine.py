"""Async engine and session factory for repositories. The composition root creates one engine per process
(and disposes it on shutdown) once the first repository needs it (feature 1.1)."""

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from policylens.core.settings import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        pool_pre_ping=True,
        connect_args={
            "timeout": 2,  # seconds to connect; a down database fails fast instead of hanging requests
            "server_settings": {"statement_timeout": str(settings.db_statement_timeout_ms)},
        },
    )


def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
