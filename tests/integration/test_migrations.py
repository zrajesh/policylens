"""Migration 0002: no drift from the SQLAlchemy tables, and it downgrades and upgrades with data present."""

import asyncio

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from policylens.db.tables import Base
from tests.conftest import ROOT

pytestmark = pytest.mark.integration


def alembic(url: str, *args: str) -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    getattr(command, args[0])(cfg, *args[1:])


async def test_tables_match_the_migrations(migrated_db_url: str) -> None:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)

    def diff(sync: Connection) -> list[object]:
        return list(compare_metadata(MigrationContext.configure(sync, opts={"compare_type": True}), Base.metadata))

    try:
        async with engine.connect() as conn:
            assert await conn.run_sync(diff) == []
    finally:
        await engine.dispose()


async def test_0002_downgrades_with_anonymous_data_and_upgrades_again(migrated_db_url: str) -> None:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            user = (await conn.execute(text("insert into users (is_anonymous) values (true) returning id"))).scalar()
            await conn.execute(
                text(
                    "insert into anon_sessions (user_id, token_hash, expires_at) "
                    "values (:u, :h, now() + interval '7 days')"
                ),
                {"u": user, "h": "7" * 64},
            )
            account = (
                await conn.execute(text("insert into users (email) values ('migrate@example.test') returning id"))
            ).scalar()
        await asyncio.to_thread(alembic, migrated_db_url, "downgrade", "0001")
        async with engine.connect() as conn:
            assert (await conn.execute(text("select count(*) from users where id = :u"), {"u": user})).scalar() == 0
            assert (await conn.execute(text("select count(*) from users where id = :u"), {"u": account})).scalar() == 1
            assert (await conn.execute(text("select to_regclass('anon_sessions')"))).scalar() is None
        await asyncio.to_thread(alembic, migrated_db_url, "upgrade", "head")
        async with engine.begin() as conn:
            assert (await conn.execute(text("select to_regclass('anon_sessions')"))).scalar() == "anon_sessions"
            await conn.execute(text("delete from users where id = :u"), {"u": account})
    finally:
        await engine.dispose()


async def test_0003_downgrades_and_upgrades_the_document_filename(migrated_db_url: str) -> None:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)

    async def has_filename() -> bool:
        async with engine.connect() as conn:
            found = await conn.execute(
                text(
                    "select 1 from information_schema.columns "
                    "where table_name = 'documents' and column_name = 'filename'"
                )
            )
            return found.first() is not None

    try:
        assert await has_filename()
        async with engine.begin() as conn:
            for bad in ("", "x" * 256):
                with pytest.raises(Exception, match="ck_documents_filename_length"):
                    async with conn.begin_nested():
                        await conn.execute(
                            text(
                                "insert into documents (policy_id, user_id, kind, storage_key, sha256, filename) "
                                "values (gen_random_uuid(), gen_random_uuid(), 'wording', 'k', :s, :f)"
                            ),
                            {"s": "a" * 64, "f": bad},
                        )
        await asyncio.to_thread(alembic, migrated_db_url, "downgrade", "0002")
        assert not await has_filename()
        await asyncio.to_thread(alembic, migrated_db_url, "upgrade", "head")
        assert await has_filename()
    finally:
        await engine.dispose()
