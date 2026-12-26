"""Integration fixtures: a real Postgres (TEST_DATABASE_URL), migrated to head once per run.

Each test gets a connection inside a transaction that is rolled back afterwards, so tests never see
each other's rows. If Postgres is not reachable the tests fail: start it with ./init.sh.
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool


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
