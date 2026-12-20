"""Backend half of the smoke test. Prints '<name> ok' per check; exits non-zero on the first failure."""

import asyncio
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from policylens.core.settings import get_settings

ROOT = Path(__file__).resolve().parent.parent


def fail(message: str) -> None:
    print(f"FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


async def check_postgres(url: str) -> None:
    head = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_current_head()
    engine = create_async_engine(url, poolclass=NullPool, connect_args={"timeout": 3})

    def current(conn: Connection) -> str | None:
        return MigrationContext.configure(conn).get_current_revision()

    try:
        async with engine.connect() as conn:
            version = (await conn.execute(text("show server_version"))).scalar_one()
            print(f"postgres ok: {version.split()[0]}")
            revision = await conn.run_sync(current)
    except OSError as exc:
        fail(f"postgres unreachable ({type(exc).__name__}); run ./init.sh")
    finally:
        await engine.dispose()
    if revision != head:
        fail(f"database at revision {revision}, expected {head}; run uv run alembic upgrade head")
    print(f"migrations ok: at head {head}")


def check_redis(url: str) -> None:
    parsed = urlparse(url)
    try:
        with socket.create_connection((parsed.hostname or "localhost", parsed.port or 6379), timeout=2) as sock:
            sock.sendall(b"PING\r\n")
            reply = sock.recv(64)
    except OSError as exc:
        fail(f"redis unreachable ({type(exc).__name__})")
    if not reply.startswith(b"+PONG"):
        fail("redis did not answer PING")
    print("redis ok")


def check_http(name: str, url: str) -> None:
    try:
        status = httpx.get(url, timeout=3).status_code
    except httpx.HTTPError as exc:
        fail(f"{name} unreachable at {url} ({type(exc).__name__})")
    if status >= 500:
        fail(f"{name} answered {status} at {url}")
    print(f"{name} ok")


def check_backend() -> None:
    import main

    with TestClient(main.app) as client:
        res = client.get("/api/v1/health")
    if res.status_code != 200:
        fail(f"backend health returned {res.status_code}")
    database = res.json()["dependencies"].get("database")
    if database != "up":
        fail(f"backend health reports the database {database}")
    print("backend ok: /api/v1/health, database up")
    chosen = main.app.state.providers.describe()
    print("providers ok: " + ", ".join(f"{cap}={name}" for cap, name in chosen.items()))


def main_() -> None:
    settings = get_settings()
    asyncio.run(check_postgres(settings.database_url))
    check_redis(settings.redis_url)
    check_http("qdrant", f"{settings.qdrant_url}/readyz")
    check_http("object storage", settings.s3_endpoint_url)
    check_http("inngest", settings.inngest_api_base.removesuffix("/v1"))
    check_backend()


if __name__ == "__main__":
    main_()
