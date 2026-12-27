"""Drive the whole app over HTTP as separate visitors (browsers), with real Postgres, Qdrant and Redis.

Each visitor keeps its own session cookie and sends it explicitly, so several visitors can share one
client. Jobs run in-process (JOBS_PROVIDER=simulator), so an upload is indexed by the time it returns.
Synthetic data only.
"""

import hashlib
import secrets
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from tests.test_acceptance_0_3 import synthetic_pdf

COOKIE = "pl_session"
CSRF = {"X-Requested-With": "policylens"}
API = "/api/v1"

# Generous limits, so only the tests about limits hit them.
RELAXED_LIMITS = {
    "RATE_UPLOADS_PER_SESSION": "1000",
    "RATE_UPLOADS_PER_IP": "1000",
    "RATE_QUESTIONS_PER_SESSION": "1000",
    "RATE_QUESTIONS_PER_IP": "1000",
    "RATE_SESSIONS_PER_IP": "1000",
}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def random_ip() -> str:
    """A synthetic address from the benchmarking range, new per visitor so per-IP counters never collide."""
    n = secrets.randbelow(2**17)
    return f"198.{18 + (n >> 16)}.{(n >> 8) & 255}.{n & 255}"


def session_cookie(response: httpx.Response) -> tuple[str, str] | None:
    """(value, full header) of the pl_session Set-Cookie header, if the response sets one."""
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        if name.strip() == COOKIE:
            return rest.split(";", 1)[0].strip().strip('"'), header
    return None


@dataclass
class Visitor:
    http: httpx.AsyncClient
    ip: str
    token: str | None = None
    responses: list[httpx.Response] = field(default_factory=list)
    # Every token this visitor was given, so the fixture can clean up after the test.
    tokens: list[str] = field(default_factory=list)

    async def request(
        self,
        method: str,
        url: str,
        *,
        cookie: bool = True,
        csrf: bool = True,
        headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        sent = {"X-Forwarded-For": self.ip} | (CSRF if csrf else {})
        if cookie and self.token:
            sent["Cookie"] = f"{COOKIE}={self.token}"
        sent |= headers or {}
        self.http.cookies.clear()
        response = await self.http.request(method, url, headers=sent, **kwargs)
        self.responses.append(response)
        if (set_cookie := session_cookie(response)) is not None:
            value, header = set_cookie
            self.token = None if (not value or "max-age=0" in header.lower()) else value
            if self.token:
                self.tokens.append(self.token)
        return response

    async def start(self) -> httpx.Response:
        response = await self.request("POST", f"{API}/session")
        assert response.status_code == 201, response.text
        assert self.token
        return response

    async def upload(
        self,
        body: str = "Cataract surgery is covered up to 40000 rupees per eye.",
        name: str = "policy.pdf",
        content: bytes | None = None,
    ) -> httpx.Response:
        """Add a policy named after the file, upload the file straight to storage and complete it (1.9).
        Returns the first response that fails, or complete's 202 ({event_id, policy_id, document_id}).
        Like the app, a refused upload removes the policy it was added to, so it uses no slot."""
        # Each upload is a different file: the same file twice is refused as a duplicate.
        pdf = content if content is not None else synthetic_pdf(f"{body} Copy {uuid.uuid4().hex[:12]}.")
        made = await self.request("POST", f"{API}/policies", json={"name": name.removesuffix(".pdf") or "Policy"})
        if made.status_code != 201:
            return made
        declared = {
            "filename": name,
            "size_bytes": len(pdf),
            "sha256": hashlib.sha256(pdf).hexdigest(),
            "content_type": "application/pdf",
        }
        policy = f"{API}/policies/{made.json()['id']}"
        started = await self.request("POST", f"{policy}/documents", json=declared)
        if started.status_code == 201:
            link = started.json()["upload"]
            stored = await self.http.request(link["method"], link["url"], content=pdf, headers=link["headers"])
            if stored.status_code != 200:
                return stored
            done = await self.request("POST", f"{API}/documents/{started.json()['document_id']}/complete")
            if done.status_code == 202:
                return done
        else:
            done = started
        await self.request("DELETE", policy)
        self.responses.remove(done)
        self.responses.append(done)  # the refusal stays the latest response
        return done

    async def ask(self, question: str = "Is cataract surgery covered?") -> httpx.Response:
        return await self.request("POST", f"{API}/query", json={"question": question, "top_k": 5})

    async def run(self, event_id: str) -> httpx.Response:
        return await self.request("GET", f"{API}/runs/{event_id}")

    async def answer(self, question: str = "Is cataract surgery covered?") -> dict[str, Any]:
        asked = await self.ask(question)
        assert asked.status_code == 202, asked.text
        run = await self.run(asked.json()["event_id"])
        assert run.status_code == 200, run.text
        body = run.json()
        assert body["status"] == "Completed", body
        output: dict[str, Any] = body["output"]
        return output


@dataclass
class Site:
    app: FastAPI
    http: httpx.AsyncClient
    db: AsyncEngine
    sim_dir: Path
    qdrant_url: str
    collection: str
    redis_url: str
    visitors: list[Visitor] = field(default_factory=list)

    def visitor(self, ip: str | None = None) -> Visitor:
        visitor = Visitor(self.http, ip or random_ip())
        self.visitors.append(visitor)
        return visitor

    async def clean_up(self) -> None:
        """Purge every session the test's visitors started (files, vectors, counters and rows)."""
        sessions = getattr(self.app.state, "sessions", None)
        if sessions is None:
            return
        for token in {t for v in self.visitors for t in v.tokens}:
            row = await self.session_row(token)
            if row is not None:
                await sessions.purge(row["user_id"])

    async def session_row(self, token: str) -> dict[str, Any] | None:
        async with self.db.connect() as conn:
            result = await conn.execute(
                text("select * from anon_sessions where token_hash = :h"), {"h": token_hash(token)}
            )
            row = result.mappings().first()
        return dict(row) if row else None

    async def user_id(self, visitor: Visitor) -> uuid.UUID:
        assert visitor.token
        row = await self.session_row(visitor.token)
        assert row is not None
        user_id: uuid.UUID = row["user_id"]
        return user_id

    async def scalar(self, sql: str, **params: Any) -> Any:
        """First column of the first row; commits, so it can also insert ... returning."""
        async with self.db.begin() as conn:
            return (await conn.execute(text(sql), params)).scalar()

    async def execute(self, sql: str, **params: Any) -> None:
        async with self.db.begin() as conn:
            await conn.execute(text(sql), params)

    async def rows_owned_by(self, user_id: uuid.UUID) -> dict[str, int]:
        counts = {}
        for table in ("policies", "documents", "conversations"):
            counts[table] = await self.scalar(f"select count(*) from {table} where user_id = :u", u=user_id)  # noqa: S608 - fixed names
        counts["users"] = await self.scalar("select count(*) from users where id = :u", u=user_id)
        counts["anon_sessions"] = await self.scalar("select count(*) from anon_sessions where user_id = :u", u=user_id)
        return counts

    async def storage_keys(self, user_id: uuid.UUID) -> list[str]:
        async with self.db.connect() as conn:
            rows = await conn.execute(text("select storage_key from documents where user_id = :u"), {"u": user_id})
            return [r[0] for r in rows]

    def files(self) -> list[str]:
        """The objects in the storage simulator."""
        root = self.sim_dir / "storage"
        if not root.exists():
            return []
        # Storage keys, without the bucket folder in front.
        found = (p.relative_to(root).as_posix().split("/", 1)[1] for p in root.rglob("*") if p.is_file())
        return sorted(key for key in found if not key.rsplit("/", 1)[-1].startswith("."))

    async def vector_count(self, user_id: uuid.UUID) -> int:
        from qdrant_client import AsyncQdrantClient
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        client = AsyncQdrantClient(url=self.qdrant_url, timeout=10)
        try:
            if not await client.collection_exists(self.collection):
                return 0
            flt = Filter(must=[FieldCondition(key="user_id", match=MatchValue(value=str(user_id)))])
            return (await client.count(self.collection, count_filter=flt, exact=True)).count
        finally:
            await client.close()

    async def redis_keys_mentioning(self, needle: str) -> list[str]:
        import redis.asyncio as redis

        client = redis.from_url(self.redis_url)
        try:
            return [key.decode() async for key in client.scan_iter(match=f"*{needle}*")]
        finally:
            await client.aclose()


OpenSite = Callable[..., AbstractAsyncContextManager[Site]]


@pytest.fixture()
def open_site(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, migrated_db_url: str) -> OpenSite:
    """Build the real app (main.create_app) against the test database; keyword arguments set env vars."""

    @asynccontextmanager
    async def _open(**env: str) -> AsyncIterator[Site]:
        sim_dir = tmp_path / "sim"
        values = {
            "DATABASE_URL": migrated_db_url,
            "SIM_DIR": str(sim_dir),
            "JOBS_PROVIDER": "simulator",
            # Nothing may reach a shared Inngest dev server from the test suite.
            "INNGEST_BASE_URL": "http://127.0.0.1:9",
            "INNGEST_API_BASE": "http://127.0.0.1:9/v1",
            "TRUST_PROXY": "1",
            # Status streams (1.11) end quickly, so a test that opens one reads the whole response.
            "STATUS_STREAM_MAX_S": "0.5",
            **RELAXED_LIMITS,
            **env,
        }
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        from main import create_app
        from policylens.core.settings import Settings

        settings = Settings()
        app = create_app(settings)
        db = create_async_engine(migrated_db_url, poolclass=NullPool)
        transport = httpx.ASGITransport(app=app, client=("10.0.0.1", 50000))
        try:
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(transport=transport, base_url="https://testserver") as http,
            ):
                site = Site(
                    app=app,
                    http=http,
                    db=db,
                    sim_dir=sim_dir,
                    qdrant_url=settings.qdrant_url,
                    collection=settings.qdrant_collection,
                    redis_url=settings.redis_url,
                )
                try:
                    yield site
                finally:
                    await site.clean_up()
        finally:
            await db.dispose()

    return _open
