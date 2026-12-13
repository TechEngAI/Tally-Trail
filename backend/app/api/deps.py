"""Shared FastAPI dependencies: settings, database, client IP and the authenticated principal.

Role guards and org scoping arrive in BE-05.
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.tokens import AUTH_REQUIRED_MESSAGE
from app.db import session as db_session
from app.services.auth import Principal, load_principal


def get_db_engine() -> AsyncEngine:
    """The app's database engine (overridable in tests)."""
    return db_session.get_engine()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """A database session for one request."""
    async for session in db_session.get_session():
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Factory for work that must commit separately from the request (e.g. rate-limit counters)."""
    return db_session.get_sessionmaker()


SettingsDep = Annotated[Settings, Depends(get_settings)]
EngineDep = Annotated[AsyncEngine, Depends(get_db_engine)]
SessionDep = Annotated[AsyncSession, Depends(get_db_session)]
SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]


def get_client_ip(request: Request, settings: SettingsDep) -> str:
    """request.client.host, or the first X-Forwarded-For address when TRUST_PROXY_HEADERS is on."""
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


ClientIpDep = Annotated[str, Depends(get_client_ip)]


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if header is None:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppError(ErrorCode.AUTH_REQUIRED, AUTH_REQUIRED_MESSAGE)
    return token.strip()


async def get_principal(request: Request, session: SessionDep) -> Principal:
    """The authenticated caller, re-checked against the database on every request."""
    token = _bearer_token(request)
    if token is None:
        raise AppError(ErrorCode.AUTH_REQUIRED, AUTH_REQUIRED_MESSAGE)
    return await load_principal(session, token)


async def get_optional_principal(request: Request, session: SessionDep) -> Principal | None:
    """Like get_principal, but None when no Authorization header is sent."""
    token = _bearer_token(request)
    if token is None:
        return None
    return await load_principal(session, token)


PrincipalDep = Annotated[Principal, Depends(get_principal)]
OptionalPrincipalDep = Annotated[Principal | None, Depends(get_optional_principal)]
