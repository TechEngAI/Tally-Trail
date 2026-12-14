"""Image storage on disk: STORAGE_DIR/images/<election_id>/<pu_id>/<upload_id>.<jpg|png>.

Paths are built only from ids (UUIDs and a validated SIM-##### unit id), never from user input.
Writes go to a temp file in the same folder, are fsynced, then renamed into place, so a reader
never sees a partial file. Bytes are stored exactly as received.
"""

import asyncio
import logging
import os
import re
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.services.images import EXTENSIONS

logger = logging.getLogger(__name__)
_PU_ID = re.compile(r"^SIM-\d{5}$")


def image_key(election_id: uuid.UUID, pu_id: str, upload_id: uuid.UUID, content_type: str) -> str:
    """Storage key relative to STORAGE_DIR: images/<election_id>/<pu_id>/<upload_id>.<ext>.

    Raises ValueError for an unexpected unit id; KeyError for a type other than JPEG/PNG.
    """
    if not _PU_ID.match(pu_id):
        raise ValueError("invalid pu_id for a storage path")
    election = uuid.UUID(str(election_id))
    upload = uuid.UUID(str(upload_id))
    return f"images/{election}/{pu_id}/{upload}.{EXTENSIONS[content_type]}"


def image_path(election_id: uuid.UUID, pu_id: str, upload_id: uuid.UUID, content_type: str) -> Path:
    """Absolute path of an upload's image under STORAGE_DIR."""
    return get_settings().storage_dir / image_key(election_id, pu_id, upload_id, content_type)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


async def write_image(path: Path, data: bytes) -> None:
    """Write the bytes atomically (temp file, fsync, rename)."""
    await asyncio.to_thread(_write_atomic, path, data)


async def delete_quietly(path: Path) -> None:
    """Best-effort removal after a failed transaction; failures are logged, never raised."""
    try:
        await asyncio.to_thread(path.unlink, True)
    except OSError:
        logger.warning("could not delete orphaned image %s", path.name, exc_info=True)


async def read_image(path: Path) -> bytes:
    return await asyncio.to_thread(path.read_bytes)
