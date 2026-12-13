"""The EXTRACT job (BE-12): two OCR reads, reconciliation, verified fields, ledger, next job.

Runs inside the job's one transaction (opened by the worker runner). Idempotent: an upload that
is already EXTRACTED or FAILED is left alone, and every write replaces what a rerun would write.
"""

import asyncio
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.enums import SourceRole, UploadStatus
from app.db.models import Upload, UploadField
from app.db.types import JsonDict
from app.ledger.events import EventType
from app.ledger.service import SYSTEM_ACTOR, append
from app.ocr.client import OcrClient, OcrConfigError, OcrRead, client_for_slot, is_transport_error
from app.repositories import extractions as extractions_repo
from app.services import storage
from app.services.reconcile import FieldResult, Typed, pu_code_number, reconcile
from app.worker.kinds import JobKind
from app.worker.queue import PermanentJobError, enqueue

_DONE = frozenset({UploadStatus.EXTRACTED, UploadStatus.FAILED})
_override: tuple[OcrClient, OcrClient] | None = None


class OcrTransportError(Exception):
    """Both reads failed in transit (timeout, 5xx, 429): the queue retries the job."""


# --- OCR clients ---------------------------------------------------------------------------------


def ocr_clients() -> tuple[OcrClient, OcrClient]:
    """The read-1 and read-2 clients from settings (or the test override).

    Raises PermanentJobError when a slot is misconfigured: retrying cannot fix settings.
    """
    if _override is not None:
        return _override
    settings = get_settings()
    try:
        return client_for_slot(settings, 1), client_for_slot(settings, 2)
    except OcrConfigError as exc:
        raise PermanentJobError(str(exc)) from exc


@contextmanager
def use_ocr_clients(read1: OcrClient, read2: OcrClient) -> Iterator[None]:
    """Use these clients for EXTRACT jobs within the block (tests and offline demos)."""
    global _override
    previous = _override
    _override = (read1, read2)
    try:
        yield
    finally:
        _override = previous


# --- helpers -------------------------------------------------------------------------------------


def parse_upload_id(payload: dict[str, Any]) -> uuid.UUID:
    """The payload's upload_id; PermanentJobError if missing or malformed."""
    try:
        return uuid.UUID(str(payload["upload_id"]))
    except (KeyError, ValueError) as exc:
        raise PermanentJobError("payload has no valid upload_id") from exc


def _typed(upload: Upload) -> Typed | None:
    """The typed record, or None for IReV mock copies (they have none)."""
    if upload.source == SourceRole.IREV_MOCK:
        return None
    return Typed(
        pu_code=pu_code_number(upload.typed_pu_code) if upload.typed_pu_code else None,
        accredited=upload.typed_accredited,
        total_valid=upload.typed_total_valid,
        rejected=upload.typed_rejected,
        total_cast=upload.typed_total_cast,
    )


def model_name(read: OcrRead) -> str:
    return f"{read.provider}/{read.model}"


def _output(read: OcrRead) -> JsonDict:
    """What is stored for a read: the model's raw JSON, or the error when there was none."""
    if read.raw:
        return dict(read.raw)
    return {"error": read.error}


def _field_row(upload_id: uuid.UUID, result: FieldResult) -> UploadField:
    return UploadField(
        upload_id=upload_id,
        field=result.field,
        read1_value=result.read1,
        read2_value=result.read2,
        words_value=result.words,
        typed_value=result.typed,
        final_value=result.final,
        confidence=result.confidence,
        verified=result.verified,
    )


def extraction_payload(
    upload_id: uuid.UUID, reads: tuple[OcrRead, OcrRead], results: list[FieldResult]
) -> dict[str, object]:
    """Ledger EXTRACTION payload (pu_code values as stored: the unit number)."""
    return {
        "upload_id": str(upload_id),
        "read_models": [model_name(reads[0]), model_name(reads[1])],
        "prompt_version": reads[0].prompt_version,
        "verified": sum(1 for r in results if r.verified),
        "low": sum(1 for r in results if r.confidence == "LOW"),
        "fields": {
            r.field: {"final": r.final, "confidence": r.confidence, "verified": r.verified}
            for r in results
        },
    }


# --- the job -------------------------------------------------------------------------------------


async def run_extraction(session: AsyncSession, payload: dict[str, Any]) -> None:
    """Extract one upload's fields. Raises OcrTransportError (retry) or PermanentJobError."""
    upload_id = parse_upload_id(payload)
    upload = await extractions_repo.lock_upload(session, upload_id)
    if upload is None:
        raise PermanentJobError("upload not found")
    if upload.status in _DONE:
        return  # already done: a rerun changes nothing

    upload.status = UploadStatus.PROCESSING
    registered = await extractions_repo.registered_voters(session, upload.pu_id)
    if registered is None:
        raise PermanentJobError("polling unit not found")
    path = storage.image_path(
        upload.election_id, upload.pu_id, upload.id, upload.image_content_type
    )
    try:
        image = await storage.read_image(path)
    except FileNotFoundError as exc:
        raise PermanentJobError("stored image is missing") from exc

    client1, client2 = ocr_clients()
    read1, read2 = await asyncio.gather(
        client1.read(image, upload.image_content_type),
        client2.read(image, upload.image_content_type),
    )
    if is_transport_error(read1) and is_transport_error(read2):
        raise OcrTransportError(f"read 1: {read1.error}; read 2: {read2.error}")

    for read_no, read in ((1, read1), (2, read2)):
        await extractions_repo.upsert_extraction(
            session,
            upload_id=upload.id,
            read_no=read_no,
            model_name=model_name(read),
            prompt_version=read.prompt_version,
            output=_output(read),
            schema_valid=read.result is not None,
        )

    # A read without a validated result (schema-invalid, refused, one-sided failure) is absent.
    results = reconcile(read1.result, read2.result, _typed(upload), registered)
    await extractions_repo.replace_fields(
        session, upload.id, [_field_row(upload.id, r) for r in results]
    )
    upload.status = UploadStatus.EXTRACTED
    await append(
        session,
        EventType.EXTRACTION,
        SYSTEM_ACTOR,
        extraction_payload(upload.id, (read1, read2), results),
    )
    await enqueue(session, JobKind.RUN_CHECKS, {"upload_id": str(upload.id)})


async def mark_failed(session: AsyncSession, payload: dict[str, Any], error_class: str) -> None:
    """Final failure of an EXTRACT job: upload FAILED, ledger EXTRACTION {failed: true}."""
    try:
        upload_id = parse_upload_id(payload)
    except PermanentJobError:
        return  # nothing to mark
    upload = await extractions_repo.lock_upload(session, upload_id)
    if upload is None or upload.status in _DONE:
        return
    upload.status = UploadStatus.FAILED
    await append(
        session,
        EventType.EXTRACTION,
        SYSTEM_ACTOR,
        {"upload_id": str(upload.id), "failed": True, "error": error_class},
    )
