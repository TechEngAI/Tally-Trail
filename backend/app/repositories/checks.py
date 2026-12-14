"""Queries for the RUN_CHECKS job: the context of one upload and its flags.

Not org-scoped from a request, by design: these run in the worker as `system` on the upload named
by a server-enqueued job. Neighbour copies are limited to the checked upload's own org; image
reuse looks across the whole election (only unit ids and hashes are read, never figures).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import UploadStatus
from app.db.models import Assignment, Flag, PollingUnit, UnitClosure, Upload, UploadField


@dataclass(frozen=True)
class ImageRow:
    upload_id: uuid.UUID
    pu_id: str
    image_sha256: str
    image_phash: str


@dataclass(frozen=True)
class VerifiedVotes:
    upload_id: uuid.UUID
    pu_id: str
    votes: dict[str, int]


async def unit(session: AsyncSession, pu_id: str) -> PollingUnit | None:
    return await session.get(PollingUnit, pu_id)


async def fields(session: AsyncSession, upload_id: uuid.UUID) -> list[UploadField]:
    result = await session.scalars(select(UploadField).where(UploadField.upload_id == upload_id))
    return list(result)


async def is_post_freeze(session: AsyncSession, assignment_id: uuid.UUID | None) -> bool:
    if assignment_id is None:
        return False
    value = await session.scalar(
        select(Assignment.is_post_freeze).where(Assignment.id == assignment_id)
    )
    return bool(value)


async def ward_neighbours(
    session: AsyncSession, unit: PollingUnit
) -> tuple[str | None, str | None]:
    """The previous (highest pu_id below) and next (lowest above) unit in the same ward."""
    same_ward = (
        PollingUnit.state == unit.state,
        PollingUnit.lga == unit.lga,
        PollingUnit.ward == unit.ward,
    )
    previous = await session.scalar(
        select(func.max(PollingUnit.pu_id)).where(*same_ward, PollingUnit.pu_id < unit.pu_id)
    )
    following = await session.scalar(
        select(func.min(PollingUnit.pu_id)).where(*same_ward, PollingUnit.pu_id > unit.pu_id)
    )
    return previous, following


async def verified_votes(
    session: AsyncSession,
    *,
    election_id: uuid.UUID,
    org_id: uuid.UUID,
    pu_id: str,
    vote_fields: Sequence[str],
) -> list[VerifiedVotes]:
    """Extracted copies from `org_id` for `pu_id` whose party votes are verified."""
    result = await session.execute(
        select(UploadField.upload_id, UploadField.field, UploadField.final_value)
        .join(Upload, UploadField.upload_id == Upload.id)
        .where(
            Upload.election_id == election_id,
            Upload.org_id == org_id,
            Upload.pu_id == pu_id,
            Upload.status == UploadStatus.EXTRACTED,
            UploadField.field.in_(vote_fields),
            UploadField.verified.is_(True),
            UploadField.final_value.is_not(None),
        )
    )
    by_upload: dict[uuid.UUID, dict[str, int]] = {}
    for upload_id, field, value in result.all():
        by_upload.setdefault(upload_id, {})[field] = int(value)
    return [
        VerifiedVotes(upload_id, pu_id, votes)
        for upload_id, votes in sorted(by_upload.items(), key=lambda item: str(item[0]))
        if len(votes) == len(vote_fields)
    ]


async def other_unit_images(
    session: AsyncSession, *, election_id: uuid.UUID, pu_id: str
) -> list[ImageRow]:
    """Every upload in the election for a unit other than `pu_id` (ids and hashes only)."""
    result = await session.execute(
        select(Upload.id, Upload.pu_id, Upload.image_sha256, Upload.image_phash).where(
            Upload.election_id == election_id, Upload.pu_id != pu_id
        )
    )
    return [ImageRow(row[0], row[1], row[2], row[3]) for row in result.all()]


async def lock_flag_key(session: AsyncSession, upload_id: uuid.UUID, check_code: str) -> None:
    """Transaction-scoped advisory lock so two jobs cannot add the same flag at once."""
    key = f"flag|{upload_id}|{check_code}"
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))


async def flag_exists(session: AsyncSession, upload_id: uuid.UUID, check_code: str) -> bool:
    found = await session.scalar(
        select(Flag.id).where(Flag.upload_id == upload_id, Flag.check_code == check_code).limit(1)
    )
    return found is not None


async def add_flag(session: AsyncSession, flag: Flag) -> Flag:
    session.add(flag)
    await session.flush()
    return flag


async def is_revealed(session: AsyncSession, election_id: uuid.UUID, pu_id: str) -> bool:
    revealed_at = await session.scalar(
        select(UnitClosure.revealed_at).where(
            UnitClosure.election_id == election_id, UnitClosure.pu_id == pu_id
        )
    )
    return revealed_at is not None
