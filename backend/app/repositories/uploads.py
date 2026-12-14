"""Queries on uploads, their fields and flags (org-scoped: keyword-only org_id from the Principal).

Two documented exceptions to org scoping:
- `image_taken_for_unit` answers yes/no across organisations, because the contract refuses the
  same image twice for a unit whoever uploaded it; it returns no row data.
- `get_for_signed_link` loads by id alone: a valid signed link token is the authority there.
"""

import uuid
from typing import Any

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import Cursor, apply_keyset
from app.db.enums import UploadStatus
from app.db.models import Flag, LedgerEntry, UnitClosure, Upload, UploadField, User


async def get_by_capture(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    uploader_id: uuid.UUID,
    client_capture_id: uuid.UUID,
) -> Upload | None:
    """The upload this user already made with this client_capture_id (idempotent retry)."""
    result = await session.execute(
        select(Upload).where(
            Upload.org_id == org_id,
            Upload.uploader_id == uploader_id,
            Upload.client_capture_id == client_capture_id,
        )
    )
    return result.scalar_one_or_none()


async def image_taken_for_unit(
    session: AsyncSession, *, election_id: uuid.UUID, pu_id: str, image_sha256: str
) -> bool:
    """Any upload (any org) of this image for this unit."""
    result = await session.execute(
        select(
            exists().where(
                Upload.election_id == election_id,
                Upload.pu_id == pu_id,
                Upload.image_sha256 == image_sha256,
            )
        )
    )
    return bool(result.scalar())


async def unit_closed_or_revealed(
    session: AsyncSession, *, election_id: uuid.UUID, pu_id: str
) -> bool:
    """True when the unit is closed or revealed, automatic reveals included (contract v1.8 §8)."""
    result = await session.execute(
        select(
            exists().where(
                UnitClosure.election_id == election_id,
                UnitClosure.pu_id == pu_id,
                or_(UnitClosure.closed_at.is_not(None), UnitClosure.revealed_at.is_not(None)),
            )
        )
    )
    return bool(result.scalar())


async def add(session: AsyncSession, upload: Upload) -> None:
    session.add(upload)
    await session.flush()


async def ledger_key_id(session: AsyncSession, seq: int) -> str | None:
    """key_id of the ledger entry that recorded an upload (the receipt's signing key)."""
    key_id = await session.scalar(select(LedgerEntry.key_id).where(LedgerEntry.seq == seq))
    return str(key_id) if key_id is not None else None


async def get_with_uploader(
    session: AsyncSession, *, org_id: uuid.UUID, upload_id: uuid.UUID
) -> tuple[Upload, str | None] | None:
    """The org's upload and its uploader's pseudonym (None for IREV_MOCK ingests)."""
    result = await session.execute(
        select(Upload, User.pseudonym)
        .outerjoin(User, Upload.uploader_id == User.id)
        .where(Upload.id == upload_id, Upload.org_id == org_id)
    )
    row = result.first()
    return (row[0], row[1]) if row else None


async def get_for_signed_link(session: AsyncSession, upload_id: uuid.UUID) -> Upload | None:
    return await session.get(Upload, upload_id)


async def fields(
    session: AsyncSession, *, org_id: uuid.UUID, upload_id: uuid.UUID
) -> list[UploadField]:
    result = await session.execute(
        select(UploadField)
        .join(Upload, UploadField.upload_id == Upload.id)
        .where(Upload.id == upload_id, Upload.org_id == org_id)
        .order_by(UploadField.field)
    )
    return list(result.scalars())


async def flags(session: AsyncSession, *, org_id: uuid.UUID, upload_id: uuid.UUID) -> list[Flag]:
    result = await session.execute(
        select(Flag)
        .join(Upload, Flag.upload_id == Upload.id)
        .where(Upload.id == upload_id, Upload.org_id == org_id)
        .order_by(Flag.created_at, Flag.check_code, Flag.id)
    )
    return list(result.scalars())


async def list_for_org(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    pu_id: str | None,
    status: UploadStatus | None,
    has_flags: bool | None,
    cursor: Cursor | None,
    limit: int,
) -> list[tuple[Upload, str | None, int, Any]]:
    """The org's uploads, newest first (keyset), with flag_count and max_severity per upload."""
    flag_stats = (
        select(
            Flag.upload_id.label("upload_id"),
            func.count(Flag.id).label("flag_count"),
            func.max(Flag.severity).label("max_severity"),
        )
        .where(Flag.upload_id.is_not(None))
        .group_by(Flag.upload_id)
        .subquery()
    )
    flag_count = func.coalesce(flag_stats.c.flag_count, 0)
    stmt = (
        select(Upload, User.pseudonym, flag_count, flag_stats.c.max_severity)
        .outerjoin(User, Upload.uploader_id == User.id)
        .outerjoin(flag_stats, flag_stats.c.upload_id == Upload.id)
        .where(Upload.org_id == org_id)
    )
    if pu_id is not None:
        stmt = stmt.where(Upload.pu_id == pu_id)
    if status is not None:
        stmt = stmt.where(Upload.status == status)
    if has_flags is not None:
        stmt = stmt.where(flag_count > 0 if has_flags else flag_count == 0)
    stmt = apply_keyset(stmt, Upload.server_received_at, Upload.id, cursor, "desc", limit)
    result = await session.execute(stmt)
    return [(row[0], row[1], int(row[2]), row[3]) for row in result]
