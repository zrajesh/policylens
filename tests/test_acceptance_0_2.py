"""Acceptance tests for feature 0.2: local services and database.

These run against a real Postgres (TEST_DATABASE_URL, default: the local policylens_test database
that ./init.sh creates). They fail, rather than skip, when Postgres is not reachable.
"""

import asyncio
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent

CORE_TABLES = {
    "users": {"id", "email", "email_verified_at", "password_hash", "name", "locale", "created_at", "deleted_at"},
    "oauth_accounts": {"id", "user_id", "provider", "provider_subject", "created_at"},
    "auth_tokens": {"id", "user_id", "purpose", "token_hash", "expires_at", "used_at"},
    "login_attempts": {"id", "email_hash", "ip_hash", "succeeded", "at"},
    "sessions": {"id", "user_id", "refresh_hash", "expires_at", "revoked_at", "user_agent"},
    "consents": {"id", "user_id", "kind", "version", "granted_at", "revoked_at"},
    "policies": {
        "id",
        "user_id",
        "insurer",
        "plan_name",
        "policy_number_enc",
        "period_start",
        "period_end",
        "status",
        "active_version",
    },
    "documents": {
        "id",
        "policy_id",
        "user_id",
        "kind",
        "storage_key",
        "sha256",
        "pages",
        "version",
        "status",
        "error",
        "created_at",
    },
    "policy_fields": {
        "id",
        "policy_id",
        "version",
        "key",
        "value",
        "unit",
        "source_document_id",
        "page",
        "clause_id",
        "confidence",
    },
    "conversations": {"id", "user_id", "policy_id", "title", "created_at"},
    "messages": {
        "id",
        "conversation_id",
        "role",
        "content",
        "answer_json",
        "model",
        "prompt_version",
        "index_version",
        "latency_ms",
        "tokens_in",
        "tokens_out",
        "cost_usd",
    },
    "feedback": {"id", "message_id", "user_id", "rating", "reasons", "comment"},
    "bill_checks": {"id", "user_id", "policy_id", "document_id", "status", "result_json"},
    "audit_log": {"id", "actor_id", "action", "resource_type", "resource_id", "request_id", "at"},
    "eval_runs": {"id", "git_sha", "dataset_version", "metrics_json", "passed", "created_at"},
}


def _test_db_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://policylens@localhost:5432/policylens_test")


def _alembic(*args: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", _test_db_url())
    getattr(command, args[0])(cfg, *args[1:])


def _tables_and_columns() -> dict[str, set[str]]:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def run() -> dict[str, set[str]]:
        engine = create_async_engine(_test_db_url())
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text("select table_name, column_name from information_schema.columns where table_schema = 'public'")
                )
                out: dict[str, set[str]] = {}
                for table, column in rows:
                    out.setdefault(table, set()).add(column)
                return out
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.mark.integration
def test_migrations_upgrade_downgrade_upgrade() -> None:
    _alembic("upgrade", "head")
    tables = _tables_and_columns()
    for name, columns in CORE_TABLES.items():
        assert name in tables, f"missing table {name}"
        assert columns <= tables[name], f"{name} missing columns {columns - tables[name]}"

    _alembic("downgrade", "base")
    assert set(_tables_and_columns()) <= {"alembic_version"}

    _alembic("upgrade", "head")
    assert set(CORE_TABLES) <= set(_tables_and_columns())


@pytest.mark.integration
def test_integration_tests_use_real_postgres_16() -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def run() -> tuple[str, int]:
        engine = create_async_engine(_test_db_url())
        try:
            async with engine.connect() as conn:
                version = (await conn.execute(text("show server_version_num"))).scalar_one()
                return engine.dialect.name, int(version)
        finally:
            await engine.dispose()

    dialect, version = asyncio.run(run())
    assert dialect == "postgresql"
    assert 160000 <= version < 170000


def test_ci_runs_backend_tests_against_postgres() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    backend = ci["jobs"]["backend"]
    images = [svc["image"] for svc in backend.get("services", {}).values()]
    assert any(image.startswith("postgres:16") for image in images), images
    assert "TEST_DATABASE_URL" in backend.get("env", {})


def test_compose_defines_every_local_service() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    services = compose["services"]
    for name in ("postgres", "redis", "qdrant", "minio", "inngest"):
        assert name in services, f"docker-compose.yml has no {name} service"
    assert services["postgres"]["image"].startswith("postgres:16")


@pytest.mark.integration
def test_smoke_test_checks_every_service() -> None:
    result = subprocess.run(
        ["./scripts/smoke-test.sh"], cwd=ROOT, capture_output=True, text=True, timeout=300, check=False
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    for line in ("postgres ok", "migrations ok", "redis ok", "qdrant ok", "object storage ok", "inngest ok"):
        assert line in result.stdout, f"smoke test did not report '{line}'"
