"""Queries on organizations (and the users/refresh tokens an org decision touches)."""

import uuid
from datetime import datetime

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import Cursor, apply_keyset
from app.db.enums import OrgStatus, OrgType
from app.db.models import Organization, RefreshToken, User


async def name_taken(session: AsyncSession, name: str) -> bool:
    """True if an organisation has this name, compared case-insensitively."""
    result = await session.execute(
        select(exists().where(func.lower(Organization.name) == name.lower()))
    )
    return bool(result.scalar())


async def party_label_taken(session: AsyncSession, label: str) -> bool:
    result = await session.execute(select(exists().where(Organization.party_label == label)))
    return bool(result.scalar())


async def email_taken(session: AsyncSession, email: str) -> bool:
    """True if any user has this (normalised) email."""
    result = await session.execute(select(exists().where(User.email == email)))
    return bool(result.scalar())


async def pseudonym_taken(session: AsyncSession, pseudonym: str) -> bool:
    result = await session.execute(select(exists().where(User.pseudonym == pseudonym)))
    return bool(result.scalar())


async def get_for_update(session: AsyncSession, org_id: uuid.UUID) -> Organization | None:
    """The organisation row, locked until the end of the transaction."""
    result = await session.execute(
        select(Organization).where(Organization.id == org_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def get_platform_org(session: AsyncSession) -> Organization | None:
    result = await session.execute(
        select(Organization).where(Organization.type == OrgType.PLATFORM).limit(1)
    )
    return result.scalar_one_or_none()


async def list_orgs(
    session: AsyncSession, status: OrgStatus | None, cursor: Cursor | None, limit: int
) -> list[Organization]:
    """Non-platform organisations, oldest first (keyset), limit + 1 rows."""
    stmt = select(Organization).where(Organization.type != OrgType.PLATFORM)
    if status is not None:
        stmt = stmt.where(Organization.status == status)
    stmt = apply_keyset(stmt, Organization.created_at, Organization.id, cursor, "asc", limit)
    result = await session.execute(stmt)
    return list(result.scalars())


async def add(session: AsyncSession, *rows: Organization | User) -> None:
    """Insert rows and flush (so ids and defaults are available)."""
    session.add_all(rows)
    await session.flush()


async def revoke_org_refresh_tokens(session: AsyncSession, org_id: uuid.UUID, at: datetime) -> int:
    """Revoke every live refresh token of the organisation's users; returns how many."""
    org_users = select(User.id).where(User.org_id == org_id)
    result = await session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id.in_(org_users),
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > at,
        )
        .values(revoked_at=at)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]  # CursorResult for UPDATE
