"""Shared FastAPI dependencies (auth, role guards and org scoping arrive in later tasks)."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings, get_settings
from app.db import session as db_session


def get_db_engine() -> AsyncEngine:
    """The app's database engine (overridable in tests)."""
    return db_session.get_engine()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """A database session for one request."""
    async for session in db_session.get_session():
        yield session


SettingsDep = Annotated[Settings, Depends(get_settings)]
EngineDep = Annotated[AsyncEngine, Depends(get_db_engine)]
SessionDep = Annotated[AsyncSession, Depends(get_db_session)]
