"""The engine applies configured limits, and the health probe tells up from down quickly."""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from policylens.adapters.probes import DatabaseProbe
from policylens.core.settings import Settings
from policylens.db.engine import create_engine, session_factory

pytestmark = pytest.mark.integration


async def test_engine_applies_statement_timeout(migrated_db_url: str) -> None:
    settings = replace(Settings(), database_url=migrated_db_url, db_statement_timeout_ms=200)
    engine = create_engine(settings)
    try:
        async with session_factory(engine)() as session:
            assert (await session.execute(text("show statement_timeout"))).scalar_one() == "200ms"
            with pytest.raises(DBAPIError, match="statement timeout"):
                await session.execute(text("select pg_sleep(2)"))
    finally:
        await engine.dispose()


async def test_probe_reports_up(migrated_db_url: str) -> None:
    assert await DatabaseProbe(migrated_db_url, 2.0).check() is True


async def test_probe_reports_down_when_nothing_listens() -> None:
    assert await DatabaseProbe("postgresql+asyncpg://policylens@127.0.0.1:1/x", 1.0).check() is False


@pytest.fixture()
async def silent_server() -> AsyncIterator[int]:
    """Accepts TCP connections and never answers: a hung database."""

    async def hold(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(30)

    server = await asyncio.start_server(hold, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield port
    finally:
        server.close()


async def test_probe_times_out_on_a_hung_database(silent_server: int) -> None:
    start = time.monotonic()
    probe = DatabaseProbe(f"postgresql+asyncpg://policylens@127.0.0.1:{silent_server}/x", 0.5)
    assert await probe.check() is False
    assert time.monotonic() - start < 2
