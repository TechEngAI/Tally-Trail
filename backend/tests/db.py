"""Test database access with transactional isolation (HK-02).

Normal tests run inside one outer transaction on one connection, rolled back at teardown:
sessions are bound to that connection with join_transaction_mode="create_savepoint", so every
`session.begin()` in services (and every `get_engine().begin()` in tests) becomes a SAVEPOINT.
Nothing is committed, so no TRUNCATE is needed between tests.

Tests marked `@pytest.mark.committing` (real commits: concurrency, separate-transaction
counters, subprocesses, schema tests, the frozen ledger vector) get the real engine and the
truncate-based cleanup instead.

Test code imports `get_sessionmaker`, `get_engine` and `create_app` from here, not from app.*,
so the same test works in either mode.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from app.api.deps import get_db_session, get_session_factory
from app.db import session as app_db
from app.main import create_app as app_create_app


@dataclass
class _State:
    connection: AsyncConnection | None = None
    maker: async_sessionmaker[AsyncSession] | None = None


_state = _State()


def activate(connection: AsyncConnection) -> None:
    """Route all test database access through `connection` (already inside a transaction)."""
    _state.connection = connection
    _state.maker = async_sessionmaker(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )


def deactivate() -> None:
    _state.connection = None
    _state.maker = None


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Sessions on the test transaction, or the app's real sessionmaker for committing tests."""
    return _state.maker if _state.maker is not None else app_db.get_sessionmaker()


class _EngineView:
    """The subset of AsyncEngine tests use: begin() and connect()."""

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[AsyncConnection]:
        if _state.connection is None:
            async with app_db.get_engine().begin() as conn:
                yield conn
        else:
            async with _state.connection.begin_nested():
                yield _state.connection

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[AsyncConnection]:
        if _state.connection is None:
            async with app_db.get_engine().connect() as conn:
                yield conn
        else:
            yield _state.connection


_engine_view = _EngineView()


def get_engine() -> _EngineView:
    return _engine_view


async def _test_session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


def _test_session_factory() -> async_sessionmaker[AsyncSession]:
    return get_sessionmaker()


def create_app() -> FastAPI:
    """The real app, with its session dependencies pointed at the test database view."""
    app = app_create_app()
    app.dependency_overrides[get_db_session] = _test_session
    app.dependency_overrides[get_session_factory] = _test_session_factory
    return app
