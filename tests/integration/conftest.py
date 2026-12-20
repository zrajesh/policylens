"""Integration fixtures: a real Postgres (TEST_DATABASE_URL), migrated to head once per run.

Each test gets a connection inside a transaction that is rolled back afterwards, so tests never see
each other's rows. If Postgres is not reachable the tests fail: start it with ./init.sh.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[2]


def _database_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://policylens@localhost:5432/policylens_test")


async def _reachable(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool, connect_args={"timeout": 3})
    try:
        async with engine.connect() as conn:
            await conn.execute(text("select 1"))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def migrated_db_url() -> str:
    url = _database_url()
    try:
        asyncio.run(_reachable(url))
    except Exception as exc:  # any connection failure means the same thing here
        pytest.fail(f"Postgres is not reachable at TEST_DATABASE_URL ({type(exc).__name__}). Run ./init.sh first.")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return url


@pytest.fixture()
async def conn(migrated_db_url: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)
    async with engine.connect() as connection:
        outer = await connection.begin()
        try:
            yield connection
        finally:
            await outer.rollback()
    await engine.dispose()


@pytest.fixture()
async def session(conn: AsyncConnection) -> AsyncSession:
    # Savepoints let a test hit a constraint violation and keep using the session.
    return AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
