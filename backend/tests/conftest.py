"""Shared pytest fixtures.

Tests run with APP_ENV=test against TEST_DATABASE_URL (which must be set in the environment:
.env inside Docker Compose, the workflow env in CI).
"""

import os
import tempfile

# Settings overrides for tests; set before any app module reads settings.
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET"] = "test-jwt-secret-not-for-production-0123456789"  # noqa: S105
# Fixed Ed25519 seed for tests only: base64url(sha256(b"tallytrail-test-signing-key")).
os.environ["SERVER_SIGNING_KEY"] = "TsBY3O-xYjfg7kzobADmN7wUGUDnNwEyNi-JtxRRL7Y"
os.environ["SERVER_KEY_ID"] = "srv-test"
# Uploaded images go to a throwaway folder, never the real STORAGE_DIR.
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="tallytrail-test-storage-")

from collections.abc import AsyncIterator  # noqa: E402

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from tests.db import create_app, get_sessionmaker  # noqa: E402

get_settings.cache_clear()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An httpx client bound to a fresh app instance (no network)."""
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """An AsyncSession on the test database; anything left uncommitted is rolled back."""
    async with get_sessionmaker()() as s:
        yield s
        await s.rollback()


@pytest.fixture(scope="session", autouse=True)
async def _dispose_engine() -> AsyncIterator[None]:
    yield
    await get_engine().dispose()
