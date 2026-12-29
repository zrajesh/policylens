import asyncio
import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from policylens.adapters.registry import CAPABILITIES, PROVIDER_KEYS

ROOT = Path(__file__).resolve().parents[1]

# Fixtures that run the whole app as browser visitors (tests/visitors.py).
pytest_plugins = ["tests.visitors"]

# Tests run the app in Inngest dev mode; production mode needs signing keys (see Settings.validate).
os.environ.setdefault("INNGEST_DEV", "1")
# APP_ENV has no default (Settings.validate); the suite is the test environment, so simulators are allowed.
os.environ["APP_ENV"] = "test"

# The suite always runs on simulators: no provider key from the environment or a .env file reaches it.
for _name in PROVIDER_KEYS:
    os.environ[_name] = ""
for _cap in CAPABILITIES:
    os.environ.pop(f"{_cap.upper()}_PROVIDER", None)
os.environ.setdefault("SIM_DIR", tempfile.mkdtemp(prefix="policylens-sim-"))
# The LLM request budget (ADR 0018) is off in the suite, whose networks are fakes, and its ledger never
# touches the real one. Tests of the budget set their own limits.
for _name in ("LLM_DAILY_REQUESTS", "LLM_REQUESTS_PER_MINUTE"):
    os.environ[_name] = "0"
os.environ["LLM_BUDGET_FILE"] = str(Path(os.environ["SIM_DIR"]) / "llm_budget.json")
# The suite never writes into the development stores: files go to a temporary folder and vectors to
# their own collection. Tests that run the whole app point it at the test database themselves.
os.environ.setdefault("QDRANT_COLLECTION", "policylens_test")


def database_url_for_tests() -> str:
    return os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://policylens@localhost:5432/policylens_test")


# Any app the suite builds talks to the test database, never the development one.
os.environ["DATABASE_URL"] = database_url_for_tests()


async def _reachable(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool, connect_args={"timeout": 3})
    try:
        async with engine.connect() as conn:
            await conn.execute(text("select 1"))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def migrated_db_url() -> str:
    """A real Postgres (TEST_DATABASE_URL), migrated to head once per run. Missing Postgres fails, never skips."""
    from alembic import command
    from alembic.config import Config

    url = database_url_for_tests()
    try:
        asyncio.run(_reachable(url))
    except Exception as exc:  # any connection failure means the same thing here
        pytest.fail(f"Postgres is not reachable at TEST_DATABASE_URL ({type(exc).__name__}). Run ./init.sh first.")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return url


@pytest.fixture(autouse=True)
def _fresh_guard_caches() -> None:
    """Under mutation testing (mutmut sets MUTANT_UNDER_TEST), workers are forked from a process whose
    memoised guard helpers are already warm, so a mutant inside them would never run. Start each test
    with empty caches there; the normal suite keeps them."""
    if os.environ.get("MUTANT_UNDER_TEST"):
        from policylens.domain import help_banner, safety

        safety._correct.cache_clear()
        help_banner._is_key.cache_clear()
