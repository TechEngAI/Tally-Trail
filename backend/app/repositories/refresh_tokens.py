"""Queries on refresh_tokens (only SHA-256 hashes are stored)."""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RefreshToken


async def insert(
    session: AsyncSession, user_id: uuid.UUID, token_hash: str, expires_at: datetime
) -> RefreshToken:
    """Store a new refresh token hash."""
    token = RefreshToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
    session.add(token)
    await session.flush()
    return token


async def get_by_hash_for_update(session: AsyncSession, token_hash: str) -> RefreshToken | None:
    """The token row with this hash, locked for the rest of the transaction."""
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    return result.scalar_one_or_none()


async def revoke(session: AsyncSession, token_id: uuid.UUID, at: datetime) -> None:
    """Revoke one token (no-op if already revoked)."""
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.id == token_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=at)
    )


async def revoke_all_live(session: AsyncSession, user_id: uuid.UUID, at: datetime) -> int:
    """Revoke every unrevoked, unexpired token of a user; returns how many."""
    result = await session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > at,
        )
        .values(revoked_at=at)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]  # CursorResult for UPDATE


async def revoke_live_for_user(
    session: AsyncSession, token_hash: str, user_id: uuid.UUID, at: datetime
) -> int:
    """Revoke the token with this hash if it belongs to the user and is live; returns 0 or 1."""
    result = await session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > at,
        )
        .values(revoked_at=at)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]  # CursorResult for UPDATE
