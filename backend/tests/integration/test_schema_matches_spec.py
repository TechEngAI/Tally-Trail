"""The Alembic migration produces docs/schema.sql, and the ORM models match the migration."""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

import asyncpg
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import app.db.models  # noqa: F401  (registers every table)
from app.core.config import get_settings
from app.db.base import Base
from tests.integration.conftest import SCHEMA_SQL, alembic_config, run_in_thread

pytestmark = [pytest.mark.slow, pytest.mark.committing]

Snapshot = dict[str, set[tuple[str, ...]]]


@dataclass(frozen=True)
class TempDatabases:
    spec_dsn: str
    migrated_url: str
    migrated_dsn: str
    tables_after_downgrade: int
    types_after_downgrade: int


def _ws(text: str) -> str:
    return " ".join(text.split())


async def snapshot(dsn: str) -> Snapshot:
    """Describe the public schema from the catalogs, ignoring object names where they may differ."""
    conn = await asyncpg.connect(dsn)
    try:
        tables = await conn.fetch(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
            "AND table_name <> 'alembic_version'"
        )
        columns = await conn.fetch(
            """
            SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod),
                   a.attnotnull::text, coalesce(pg_get_expr(d.adbin, d.adrelid), '')
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.attnum > 0
              AND NOT a.attisdropped AND c.relname <> 'alembic_version'
            """
        )
        enums = await conn.fetch(
            """
            SELECT t.typname, string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder)
            FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = 'public' GROUP BY t.typname
            """
        )
        indexes = await conn.fetch(
            "SELECT tablename, indexdef FROM pg_indexes "
            "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
        )
        constraints = await conn.fetch(
            """
            SELECT c.contype::text, c.conrelid::regclass::text, pg_get_constraintdef(c.oid)
            FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
            WHERE n.nspname = 'public' AND c.contype IN ('c', 'f', 'p', 'u')
              AND c.conrelid::regclass::text <> 'alembic_version'
            """
        )
        triggers = await conn.fetch(
            "SELECT tgrelid::regclass::text, pg_get_triggerdef(oid) FROM pg_trigger "
            "WHERE NOT tgisinternal"
        )
        functions = await conn.fetch(
            """
            SELECT p.proname, pg_get_function_result(p.oid), p.prosrc
            FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public'
            """
        )
        extensions = await conn.fetch("SELECT extname FROM pg_extension")
    finally:
        await conn.close()

    return {
        "tables": {(r[0],) for r in tables},
        "columns": {tuple(str(v) for v in r) for r in columns},
        "enums": {(r[0], r[1]) for r in enums},
        "indexes": {(r[0], re.sub(r"INDEX \S+ ON", "INDEX ON", r[1])) for r in indexes},
        "constraints": {(r[0], r[1], r[2]) for r in constraints},
        "triggers": {(r[0], re.sub(r"TRIGGER \S+ ", "TRIGGER ", r[1])) for r in triggers},
        "functions": {(r[0], r[1], _ws(r[2])) for r in functions},
        "extensions": {(r[0],) for r in extensions},
    }


def diff(spec: Snapshot, migrated: Snapshot) -> list[str]:
    """Human-readable differences between two snapshots."""
    lines: list[str] = []
    for category in spec:
        for item in sorted(spec[category] - migrated[category]):
            lines.append(f"{category}: only in schema.sql: {item}")
        for item in sorted(migrated[category] - spec[category]):
            lines.append(f"{category}: only in migration: {item}")
    return lines


# Fixed scratch databases, created once and reset with DROP SCHEMA on every run. Dropping a
# database forces a checkpoint, which can stall for minutes on Docker Desktop volumes.
SPEC_DB = "tallytrail_schema_spec"
MIGRATED_DB = "tallytrail_schema_migrated"


async def reset_public_schema(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
    finally:
        await conn.close()


@pytest.fixture(scope="module")
async def temp_databases() -> AsyncIterator[TempDatabases]:
    base = make_url(get_settings().effective_database_url)
    spec_db, migrated_db = SPEC_DB, MIGRATED_DB

    def dsn(db: str) -> str:
        return base.set(drivername="postgresql", database=db).render_as_string(hide_password=False)

    admin = create_async_engine(base, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    async with admin.connect() as conn:
        for db in (spec_db, migrated_db):
            exists = await conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": db}
            )
            if exists.first() is None:
                await conn.exec_driver_sql(f'CREATE DATABASE "{db}"')
    await admin.dispose()
    for db in (spec_db, migrated_db):
        await reset_public_schema(dsn(db))
    try:
        spec_conn = await asyncpg.connect(dsn(spec_db))
        try:
            await spec_conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        finally:
            await spec_conn.close()

        migrated_url = base.set(database=migrated_db).render_as_string(hide_password=False)
        cfg = alembic_config(migrated_url)
        run_in_thread(command.upgrade, cfg, "head")
        run_in_thread(command.downgrade, cfg, "base")
        counts = await asyncpg.connect(dsn(migrated_db))
        try:
            tables = await counts.fetchval(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' "
                "AND table_name <> 'alembic_version'"
            )
            types = await counts.fetchval(
                "SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
                "WHERE n.nspname = 'public' AND t.typtype = 'e'"
            )
        finally:
            await counts.close()
        run_in_thread(command.upgrade, cfg, "head")

        yield TempDatabases(dsn(spec_db), migrated_url, dsn(migrated_db), tables, types)
    finally:
        for db in (spec_db, migrated_db):
            await reset_public_schema(dsn(db))


async def test_upgrade_downgrade_upgrade_on_empty_database(temp_databases: TempDatabases) -> None:
    # Fixture ran upgrade head -> downgrade base -> upgrade head without errors.
    assert temp_databases.tables_after_downgrade == 0
    assert temp_databases.types_after_downgrade == 0


async def test_schema_matches_spec(temp_databases: TempDatabases) -> None:
    spec = await snapshot(temp_databases.spec_dsn)
    migrated = await snapshot(temp_databases.migrated_dsn)
    assert spec["tables"], "schema.sql produced no tables"
    differences = diff(spec, migrated)
    assert not differences, "migration differs from docs/schema.sql:\n" + "\n".join(differences)


async def test_models_match_migration(temp_databases: TempDatabases) -> None:
    engine = create_async_engine(temp_databases.migrated_url, poolclass=NullPool)

    def compare(conn: Connection) -> list[object]:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))

    async with engine.connect() as conn:
        changes = await conn.run_sync(compare)
    await engine.dispose()
    assert changes == [], f"models differ from the migration: {changes}"
