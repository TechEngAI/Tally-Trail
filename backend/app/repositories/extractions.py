"""Queries for the EXTRACT job: the upload under lock, its reads (extractions) and its fields.

Not org-scoped, by design: these run in the worker as `system`, on the upload named by the job
payload, which the server itself enqueued. No request input reaches them.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Extraction, PollingUnit, Upload, UploadField
from app.db.types import JsonDict


async def lock_upload(session: AsyncSession, upload_id: uuid.UUID) -> Upload | None:
    """The upload, row-locked (SELECT ... FOR UPDATE) until the transaction ends."""
    result = await session.execute(select(Upload).where(Upload.id == upload_id).with_for_update())
    return result.scalar_one_or_none()


async def registered_voters(session: AsyncSession, pu_id: str) -> int | None:
    value = await session.scalar(
        select(PollingUnit.registered_voters).where(PollingUnit.pu_id == pu_id)
    )
    return int(value) if value is not None else None


async def upsert_extraction(
    session: AsyncSession,
    *,
    upload_id: uuid.UUID,
    read_no: int,
    model_name: str,
    prompt_version: str,
    output: JsonDict,
    schema_valid: bool,
) -> None:
    """Insert or replace the read `read_no` (1 or 2) of an upload."""
    values = {
        "model_name": model_name,
        "prompt_version": prompt_version,
        "output": output,
        "schema_valid": schema_valid,
    }
    statement = insert(Extraction).values(upload_id=upload_id, read_no=read_no, **values)
    await session.execute(
        statement.on_conflict_do_update(index_elements=["upload_id", "read_no"], set_=values)
    )


async def replace_fields(
    session: AsyncSession, upload_id: uuid.UUID, rows: Sequence[UploadField]
) -> None:
    """Delete the upload's field rows and insert `rows` in their place."""
    await session.execute(delete(UploadField).where(UploadField.upload_id == upload_id))
    session.add_all(rows)
    await session.flush()
