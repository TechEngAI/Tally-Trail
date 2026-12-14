"""Queries on invites (org-scoped: keyword-only org_id from the Principal) and related lookups.

Documented exceptions to org scoping (contract v1.6 §7, platform bootstrap of a second admin):
`get_any_for_update` and `list_platform_admin_invites` serve PLATFORM_ADMIN routes, whose role is
the authority across organisations. They only ever return ORG_ADMIN invites to those routes.
"""

import uuid
from datetime import datetime

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import Cursor, apply_keyset
from app.db.enums import InviteStatus, UserRole
from app.db.models import Assignment, Election, Invite, Organization, PollingUnit, User

OPEN_STATUSES = (InviteStatus.PROPOSED, InviteStatus.APPROVED)


def _effective_status_is(status: InviteStatus, now: datetime) -> ColumnElement[bool]:
    """SQL condition matching the *effective* (lazily expired) status."""
    if status == InviteStatus.EXPIRED:
        return or_(
            Invite.status == InviteStatus.EXPIRED,
            and_(Invite.status.in_(OPEN_STATUSES), Invite.expires_at <= now),
        )
    if status in OPEN_STATUSES:
        return and_(Invite.status == status, Invite.expires_at > now)
    return Invite.status == status


async def lock_unit_proposals(session: AsyncSession, *, org_id: uuid.UUID, pu_id: str) -> None:
    """Serialise proposals for one org and unit until the end of the transaction."""
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"invite:{org_id}:{pu_id}", 0)))
    )


async def open_invite_exists(
    session: AsyncSession, *, org_id: uuid.UUID, election_id: uuid.UUID, pu_id: str, now: datetime
) -> bool:
    """An unexpired PROPOSED or APPROVED invite for this org, election and unit."""
    result = await session.execute(
        select(
            exists().where(
                Invite.org_id == org_id,
                Invite.election_id == election_id,
                Invite.pu_id == pu_id,
                Invite.status.in_(OPEN_STATUSES),
                Invite.expires_at > now,
            )
        )
    )
    return bool(result.scalar())


async def active_assignment_exists(
    session: AsyncSession, *, org_id: uuid.UUID, election_id: uuid.UUID, pu_id: str
) -> bool:
    result = await session.execute(
        select(
            exists().where(
                Assignment.org_id == org_id,
                Assignment.election_id == election_id,
                Assignment.pu_id == pu_id,
                Assignment.revoked_at.is_(None),
            )
        )
    )
    return bool(result.scalar())


async def unit_exists(session: AsyncSession, pu_id: str) -> bool:
    result = await session.execute(select(exists().where(PollingUnit.pu_id == pu_id)))
    return bool(result.scalar())


async def user_email_taken(session: AsyncSession, email: str) -> bool:
    result = await session.execute(select(exists().where(User.email == email)))
    return bool(result.scalar())


async def user_phone_taken(session: AsyncSession, phone: str) -> bool:
    result = await session.execute(select(exists().where(User.phone == phone)))
    return bool(result.scalar())


async def get_for_update(
    session: AsyncSession, *, org_id: uuid.UUID, invite_id: uuid.UUID
) -> Invite | None:
    """The org's invite, locked; None if missing or another org's."""
    result = await session.execute(
        select(Invite).where(Invite.id == invite_id, Invite.org_id == org_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def get_by_code_hash_for_update(session: AsyncSession, code_hash: str) -> Invite | None:
    """The invite with this code hash, locked (not org-scoped: the code is the authority)."""
    result = await session.execute(
        select(Invite).where(Invite.code_hash == code_hash).with_for_update()
    )
    return result.scalar_one_or_none()


async def code_hash_taken(session: AsyncSession, code_hash: str) -> bool:
    result = await session.execute(select(exists().where(Invite.code_hash == code_hash)))
    return bool(result.scalar())


async def list_for_org(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    status: InviteStatus | None,
    pu_id: str | None,
    now: datetime,
    cursor: Cursor | None,
    limit: int,
) -> list[Invite]:
    """The org's invites, newest first (keyset), limit + 1 rows. `status` is the effective one."""
    stmt = select(Invite).where(Invite.org_id == org_id)
    if status is not None:
        stmt = stmt.where(_effective_status_is(status, now))
    if pu_id is not None:
        stmt = stmt.where(Invite.pu_id == pu_id)
    stmt = apply_keyset(stmt, Invite.created_at, Invite.id, cursor, "desc", limit)
    return list((await session.execute(stmt)).scalars())


async def pseudonyms(session: AsyncSession, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Pseudonym per user id."""
    if not user_ids:
        return {}
    result = await session.execute(select(User.id, User.pseudonym).where(User.id.in_(user_ids)))
    return {row.id: row.pseudonym for row in result}


async def get_election(session: AsyncSession, election_id: uuid.UUID) -> Election | None:
    return await session.get(Election, election_id)


async def add(session: AsyncSession, *rows: Invite | User | Assignment) -> None:
    session.add_all(rows)
    await session.flush()


# ---- platform bootstrap (contract v1.6 §7) ----------------------------------------------------


def _active_admin_count(org_id: InstrumentedAttribute[uuid.UUID]) -> ColumnElement[int]:
    """Correlated count of the org's active ORG_ADMIN users."""
    return (
        select(func.count())
        .select_from(User)
        .where(User.org_id == org_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True))
        .scalar_subquery()
    )


async def get_any_for_update(session: AsyncSession, invite_id: uuid.UUID) -> Invite | None:
    """Any org's invite by id, locked (platform routes only)."""
    result = await session.execute(select(Invite).where(Invite.id == invite_id).with_for_update())
    return result.scalar_one_or_none()


async def lock_org(session: AsyncSession, org_id: uuid.UUID) -> None:
    """Lock the organisation row until the end of the transaction."""
    await session.execute(
        select(Organization.id).where(Organization.id == org_id).with_for_update()
    )


async def count_active_admins(session: AsyncSession, org_id: uuid.UUID) -> int:
    result = await session.execute(
        select(func.count())
        .select_from(User)
        .where(User.org_id == org_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True))
    )
    return int(result.scalar_one())


async def list_platform_admin_invites(
    session: AsyncSession,
    *,
    status: InviteStatus,
    now: datetime,
    cursor: Cursor | None,
    limit: int,
) -> list[Invite]:
    """ORG_ADMIN invites (effective `status`) of one-admin orgs, newest first (limit + 1)."""
    stmt = select(Invite).where(
        Invite.role == UserRole.ORG_ADMIN,
        _effective_status_is(status, now),
        _active_admin_count(Invite.org_id) == 1,
    )
    stmt = apply_keyset(stmt, Invite.created_at, Invite.id, cursor, "desc", limit)
    return list((await session.execute(stmt)).scalars())
