"""Reachability probes used by the health service."""

import asyncio

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


class HttpProbe:
    def __init__(self, url: str, timeout_s: float) -> None:
        self._url = url
        self._timeout_s = timeout_s

    async def check(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                res = await client.get(self._url)
        except httpx.HTTPError:
            return False
        return res.status_code < 500


class DatabaseProbe:
    """Opens a fresh connection per check (no pool), so health reports whether a new connection works
    now, never a stale pooled one, and holds no connection between checks."""

    def __init__(self, database_url: str, timeout_s: float) -> None:
        self._engine = create_async_engine(database_url, poolclass=NullPool, connect_args={"timeout": timeout_s})
        self._timeout_s = timeout_s

    async def check(self) -> bool:
        try:
            async with asyncio.timeout(self._timeout_s), self._engine.connect() as conn:
                await conn.execute(text("select 1"))
        except (TimeoutError, SQLAlchemyError, OSError):
            return False
        return True
