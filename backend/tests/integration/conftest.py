"""Integration fixtures: migrate tallytrail_test and load the 900 units once per session.

Isolation (HK-02): each test runs in a transaction that is rolled back (see tests/db.py).
Tests marked `committing` really commit; for them the tables are emptied before and after.
"""

from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db.base import Base
from app.db.session import get_engine, get_sessionmaker
from app.services.polling_units import load_units, read_units_file
from tests import db as test_db

BACKEND_DIR = Path(__file__).resolve().parents[2]
# Repo root locally and in CI; "/" inside the api container, where make test mounts /data and /docs.
REPO_ROOT = BACKEND_DIR.parent
UNITS_CSV = REPO_ROOT / "data" / "polling_units_synthetic.csv"
SCHEMA_SQL = REPO_ROOT / "docs" / "schema.sql"


CLEANED_TABLES = [t.name for t in Base.metadata.sorted_tables if t.name != "polling_units"]
# The bigserial keys (CLAUDE.md §7); restarted before each test so ledger seq starts at 1.
SERIAL_KEYS = (
    ("ledger_entries", "seq"),
    ("jobs", "id"),
    ("merkle_roots", "id"),
    ("flag_events", "id"),
)


def alembic_config(url: str | None = None) -> Config:
    """Alembic config for the backend; `url` overrides the Settings database."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    if url is not None:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def run_in_thread(fn: Callable[..., Any], *args: Any) -> Any:
    """Run Alembic (which calls asyncio.run) outside the test event loop."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(fn, *args).result()


@pytest.fixture(scope="session")
def migrated_test_db() -> None:
    run_in_thread(command.upgrade, alembic_config(), "head")


async def truncate_all() -> None:
    """Empty every table except polling_units, and restart the bigserial keys.

    TRUNCATE does not fire row-level triggers, so the append-only triggers on ledger_entries,
    merkle_roots, merkle_anchors, flag_events and flags do not stop it. This is for tests only.
    Only non-empty tables are truncated: TRUNCATE rewrites and fsyncs every table it names.
    """
    async with get_engine().begin() as conn:
        probe = " UNION ALL ".join(
            # Table names come from our own metadata, not from input.
            f"SELECT '{name}' WHERE EXISTS (SELECT 1 FROM {name})"  # noqa: S608
            for name in CLEANED_TABLES
        )
        dirty = [row[0] for row in await conn.execute(text(probe))]
        if dirty:
            await conn.execute(text(f"TRUNCATE {', '.join(dirty)} CASCADE"))
        for table, column in SERIAL_KEYS:
            await conn.execute(
                text(f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'), 1, false)")
            )


@pytest.fixture(scope="session")
async def units_loaded(migrated_test_db: None) -> None:
    """Committed once, before any test: start from empty tables plus the 900 units."""
    await truncate_all()
    units = read_units_file(UNITS_CSV)
    async with get_sessionmaker()() as session:
        await load_units(session, units)


@pytest.fixture(autouse=True)
async def db_isolation(request: pytest.FixtureRequest, units_loaded: None) -> AsyncIterator[None]:
    """Roll each test back; `committing` tests commit for real and are cleaned up around."""
    if request.node.get_closest_marker("committing"):
        await truncate_all()
        try:
            yield
        finally:
            await truncate_all()
        return

    connection = await get_engine().connect()
    outer = await connection.begin()
    test_db.activate(connection)
    try:
        yield
    finally:
        test_db.deactivate()
        await outer.rollback()
        await connection.close()
