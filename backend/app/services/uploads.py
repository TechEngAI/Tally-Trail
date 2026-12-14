"""Upload intake (contract §8): ordered checks, byte-exact storage, ledger, signed receipt, EXTRACT.

Check order (first failure wins):
 1. rate limit (30/min/user, every attempt counts)   -> RATE_LIMITED       (dependency)
 2. election phase POLLING or CLOSED                 -> ELECTION_NOT_ACTIVE
 3. capture parses (strict)                          -> VALIDATION_FAILED (capture.<path>)
 4. key_fingerprint is the caller's active device    -> DEVICE_REVOKED
 5. signature over canonical(capture) verifies       -> SIGNATURE_INVALID
 6. SHA-256(image) == capture.image_sha256           -> SIGNATURE_INVALID
 7. readable JPEG/PNG <= 8 MB, no EXIF               -> IMAGE_INVALID / METADATA_PRESENT
 8. active assignment to pu_id in election_id        -> NOT_ASSIGNED
 9. same client_capture_id by this user              -> 200 with the stored receipt
    same image already uploaded for this unit        -> DUPLICATE_IMAGE

An image over 8 MB is refused while streaming (the bytes needed for steps 5-6 never fully
arrive), so it fails IMAGE_INVALID right after steps 3-4.
Failures of steps 4-9 also write ledger UPLOAD_REJECTED in a separate committed transaction.
"""

import asyncio
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.canonical import canonical_json
from app.core.device_keys import verify_device_signature
from app.core.encoding import sha256_hex
from app.core.errors import AppError, ErrorCode
from app.core.pagination import PageParams, page
from app.core.time import to_iso, utcnow
from app.db.enums import UploadStatus, UserRole
from app.db.models import Flag, Upload, UploadField
from app.ledger import EventType, keys
from app.ledger import append as ledger_append
from app.repositories import devices as devices_repo
from app.repositories import uploads as uploads_repo
from app.schemas.upload import CaptureRecord
from app.services import elections as elections_service
from app.services import images, rate_limit, storage
from app.services.auth import Principal
from app.services.election_phase import ElectionPhase, election_phase
from app.services.reconcile import FIELD_ORDER
from app.services.scope import require_assignment, source_role
from app.worker.kinds import JobKind
from app.worker.queue import enqueue

UPLOAD_WINDOW_SECONDS = 60
UPLOAD_LIMIT = 30
OPEN_PHASES = frozenset({ElectionPhase.POLLING, ElectionPhase.CLOSED})
REJECTED_CODES = frozenset(
    {
        ErrorCode.DEVICE_REVOKED,
        ErrorCode.SIGNATURE_INVALID,
        ErrorCode.IMAGE_INVALID,
        ErrorCode.METADATA_PRESENT,
        ErrorCode.NOT_ASSIGNED,
        ErrorCode.DUPLICATE_IMAGE,
    }
)
VALIDATION_MESSAGE = "The request failed validation."
NOT_FOUND_MESSAGE = "The resource was not found."


@dataclass(frozen=True)
class UploadRequest:
    image: bytes | None
    capture: str | None
    signature: str | None
    image_too_large: bool


@dataclass(frozen=True)
class UploadResult:
    upload: Upload
    receipt: dict[str, Any]
    key_id: str
    server_signature: str
    replayed: bool


@dataclass(frozen=True)
class UploadDetail:
    upload: Upload
    uploader: str | None
    fields: list[UploadField]
    flags: list[Flag]


@dataclass(frozen=True)
class UploadSummary:
    upload: Upload
    uploader: str | None
    flag_count: int
    max_severity: Any


def _validation(field: str, issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED, VALIDATION_MESSAGE, details=[{"field": field, "issue": issue}]
    )


# ---- steps 1-3 -------------------------------------------------------------------------------


async def check_rate(
    session_factory: async_sessionmaker[AsyncSession], principal: Principal
) -> None:
    """Step 1: count this attempt (committed separately); refuse after 30 per minute per user."""
    async with session_factory() as session, session.begin():
        count = await rate_limit.hit(
            session, f"upload:user:{principal.user_id}", UPLOAD_WINDOW_SECONDS
        )
    if count > UPLOAD_LIMIT:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Too many uploads. Try again shortly.",
            headers={"Retry-After": str(rate_limit.retry_after(UPLOAD_WINDOW_SECONDS))},
        )


async def check_phase(session: AsyncSession) -> None:
    """Step 2: uploads only while POLLING or CLOSED (contract v1.3)."""
    async with session.begin():
        election = await elections_service.get_current(session)
    if election is None or election_phase(election, utcnow()) not in OPEN_PHASES:
        raise AppError(
            ErrorCode.ELECTION_NOT_ACTIVE, "Uploads are accepted only once polls have opened."
        )


def parse_capture(raw: str | None) -> tuple[CaptureRecord, dict[str, Any]]:
    """Step 3: strict parse. Returns the model and the parsed JSON object (what was signed)."""
    if raw is None:
        raise _validation("capture", "required")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise _validation("capture", "must be a JSON object") from exc
    if not isinstance(data, dict):
        raise _validation("capture", "must be a JSON object")
    try:
        capture = CaptureRecord.model_validate(data)
    except ValidationError as exc:
        details = [
            {
                "field": ".".join(["capture", *(str(p) for p in err["loc"])]),
                "issue": str(err["msg"]),
            }
            for err in exc.errors()
        ]
        raise AppError(ErrorCode.VALIDATION_FAILED, VALIDATION_MESSAGE, details=details) from exc
    return capture, data


# ---- steps 4-9 and the write -------------------------------------------------------------------


async def _record_rejection(
    session_factory: async_sessionmaker[AsyncSession],
    principal: Principal,
    code: ErrorCode,
    capture: CaptureRecord,
) -> None:
    async with session_factory() as session, session.begin():
        await ledger_append(
            session,
            EventType.UPLOAD_REJECTED,
            principal.pseudonym,
            {
                # "error_code", not "code": the ledger guard refuses "code" keys (invite codes).
                "error_code": code.value,
                "pu_id": capture.pu_id,
                "key_fingerprint": capture.key_fingerprint,
                "client_capture_id": str(capture.client_capture_id),
            },
        )


async def _replay(session: AsyncSession, upload: Upload) -> UploadResult:
    """The original response for an idempotent retry (no new ledger entry, no new job)."""
    assert upload.receipt is not None and upload.receipt_signature is not None  # noqa: S101
    assert upload.ledger_seq is not None  # noqa: S101 (set in the same transaction as the upload)
    key_id = await uploads_repo.ledger_key_id(session, upload.ledger_seq) or keys.key_id()
    return UploadResult(upload, upload.receipt, key_id, upload.receipt_signature, replayed=True)


async def create_upload(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    principal: Principal,
    request: UploadRequest,
) -> UploadResult:
    """Steps 2-9 and the write. Raises the contract errors listed in the module docstring."""
    await check_phase(session)
    capture, signed_object = parse_capture(request.capture)
    if request.signature is None:
        raise _validation("signature", "required")
    if request.image is None and not request.image_too_large:
        raise _validation("image", "required")
    try:
        return await _checked_create(session, principal, request, capture, signed_object)
    except AppError as error:
        if error.code in REJECTED_CODES:
            await _record_rejection(session_factory, principal, error.code, capture)
        raise


async def _checked_create(
    session: AsyncSession,
    principal: Principal,
    request: UploadRequest,
    capture: CaptureRecord,
    signed_object: dict[str, Any],
) -> UploadResult:
    path: Path | None = None
    try:
        async with session.begin():
            # 4. the key must be the caller's active device
            device = await devices_repo.get_active_for_user(session, principal.user_id)
            if device is None or device.key_fingerprint != capture.key_fingerprint:
                raise AppError(
                    ErrorCode.DEVICE_REVOKED, "This signing device is revoked or unknown."
                )
            # 5. signature over the re-canonicalised capture (key order, whitespace irrelevant)
            assert request.signature is not None  # noqa: S101 (checked by the caller)
            if not verify_device_signature(
                device.public_key_jwk, canonical_json(signed_object), request.signature
            ):
                raise AppError(
                    ErrorCode.SIGNATURE_INVALID, "The capture signature does not verify."
                )
            if request.image_too_large or request.image is None:
                raise images.image_invalid("larger than 8 MB")
            # 6. the image is the one that was signed
            if sha256_hex(request.image) != capture.image_sha256:
                raise AppError(
                    ErrorCode.SIGNATURE_INVALID, "The image does not match the signed hash."
                )
            # 7. image checks (Pillow work off the event loop)
            checked = await asyncio.to_thread(images.check_image, request.image)
            # 8. assignment
            assignment = await require_assignment(
                session, principal, capture.pu_id, capture.election_id
            )
            # 9. idempotent retry, then duplicate image for this unit
            existing = await uploads_repo.get_by_capture(
                session,
                org_id=principal.org_id,
                uploader_id=principal.user_id,
                client_capture_id=capture.client_capture_id,
            )
            if existing is not None:
                return await _replay(session, existing)
            if await uploads_repo.image_taken_for_unit(
                session,
                election_id=capture.election_id,
                pu_id=capture.pu_id,
                image_sha256=capture.image_sha256,
            ):
                raise AppError(
                    ErrorCode.DUPLICATE_IMAGE, "This image has already been uploaded for this unit."
                )

            # ---- write: image, upload row, ledger UPLOAD, receipt, EXTRACT job ----
            phash = await asyncio.to_thread(images.perceptual_hash, request.image)
            upload_id = uuid.uuid4()
            path = storage.image_path(
                capture.election_id, capture.pu_id, upload_id, checked.content_type
            )
            await storage.write_image(path, request.image)
            # Late: the unit is already closed or revealed (contract v1.8 §8).
            is_late = await uploads_repo.unit_closed_or_revealed(
                session, election_id=capture.election_id, pu_id=capture.pu_id
            )
            source = source_role(principal)
            now = utcnow()
            upload = Upload(
                id=upload_id,
                election_id=capture.election_id,
                assignment_id=assignment.id,
                pu_id=capture.pu_id,
                org_id=principal.org_id,
                source=source,
                uploader_id=principal.user_id,
                device_id=device.id,
                client_capture_id=capture.client_capture_id,
                image_path=storage.image_key(
                    capture.election_id, capture.pu_id, upload_id, checked.content_type
                ),
                image_content_type=checked.content_type,
                image_sha256=capture.image_sha256,
                image_phash=phash,
                capture_record=signed_object,
                device_signature=request.signature,
                device_time=capture.device_time,
                server_received_at=now,
                typed_pu_code=capture.typed.pu_code,
                typed_accredited=capture.typed.accredited,
                typed_total_valid=capture.typed.total_valid,
                typed_rejected=capture.typed.rejected,
                typed_total_cast=capture.typed.total_cast,
                is_late=is_late,
                status=UploadStatus.QUEUED,
            )
            try:
                async with session.begin_nested():
                    await uploads_repo.add(session, upload)
            except IntegrityError as exc:  # a concurrent request inserted the same capture or image
                if "uploads_capture_unique" in str(exc.orig):
                    raise AppError(
                        ErrorCode.CONFLICT, "This capture is being uploaded already."
                    ) from exc
                raise AppError(
                    ErrorCode.DUPLICATE_IMAGE, "This image has already been uploaded for this unit."
                ) from exc

            entry = await ledger_append(
                session,
                EventType.UPLOAD,
                principal.pseudonym,
                {
                    "upload_id": str(upload_id),
                    "election_id": str(capture.election_id),
                    "pu_id": capture.pu_id,
                    "source": source.value,
                    "image_sha256": capture.image_sha256,
                    "image_phash": phash,
                    "client_capture_id": str(capture.client_capture_id),
                    "typed": capture.typed.model_dump(),
                    "is_late": is_late,
                    "key_fingerprint": capture.key_fingerprint,
                    "device_time": to_iso(capture.device_time),
                },
            )
            receipt = {
                "upload_id": str(upload_id),
                "election_id": str(capture.election_id),
                "pu_id": capture.pu_id,
                "image_sha256": capture.image_sha256,
                "client_capture_id": str(capture.client_capture_id),
                "uploader": principal.pseudonym,
                "server_received_at": to_iso(now),
                "ledger_seq": entry.seq,
                "ledger_entry_hash": entry.entry_hash,
            }
            signature = keys.sign(canonical_json(receipt))
            upload.receipt = receipt
            upload.receipt_signature = signature
            upload.ledger_seq = entry.seq
            await session.flush()
            await enqueue(session, JobKind.EXTRACT, {"upload_id": str(upload_id)})
            return UploadResult(upload, receipt, keys.key_id(), signature, replayed=False)
    except BaseException:
        if path is not None:
            await storage.delete_quietly(path)
        raise


# ---- reads -------------------------------------------------------------------------------------


async def get_detail(
    session: AsyncSession, principal: Principal, upload_id: uuid.UUID
) -> UploadDetail:
    """The uploader, or an ORG_ADMIN of the same org, may see an upload; others get NOT_FOUND."""
    async with session.begin():
        found = await uploads_repo.get_with_uploader(
            session, org_id=principal.org_id, upload_id=upload_id
        )
        if found is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        upload, uploader = found
        if principal.role == UserRole.OFFICER and upload.uploader_id != principal.user_id:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        fields: list[UploadField] = []
        if upload.status == UploadStatus.EXTRACTED:  # contract §8: [] until EXTRACTED
            rows = await uploads_repo.fields(session, org_id=principal.org_id, upload_id=upload_id)
            fields = sorted(rows, key=lambda row: FIELD_ORDER.get(row.field, len(FIELD_ORDER)))
        flags = await uploads_repo.flags(session, org_id=principal.org_id, upload_id=upload_id)
    return UploadDetail(upload, uploader, fields, flags)


async def read_image_for_link(session: AsyncSession, upload_id: uuid.UUID) -> tuple[bytes, str]:
    """Bytes and content type of an upload's image (the caller has checked the link token)."""
    async with session.begin():
        upload = await uploads_repo.get_for_signed_link(session, upload_id)
    if upload is None:
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
    path = storage.image_path(
        upload.election_id, upload.pu_id, upload.id, upload.image_content_type
    )
    try:
        data = await storage.read_image(path)
    except FileNotFoundError as exc:
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE) from exc
    return data, upload.image_content_type


async def list_org_uploads(
    session: AsyncSession,
    principal: Principal,
    pu_id: str | None,
    status: UploadStatus | None,
    has_flags: bool | None,
    params: PageParams,
) -> tuple[list[UploadSummary], str | None]:
    """The caller's org uploads, newest first, with flag counts."""
    async with session.begin():
        rows = await uploads_repo.list_for_org(
            session,
            org_id=principal.org_id,
            pu_id=pu_id,
            status=status,
            has_flags=has_flags,
            cursor=params.cursor,
            limit=params.limit,
        )
    items, next_cursor = page(rows, params.limit, key=lambda r: (r[0].server_received_at, r[0].id))
    return [UploadSummary(*row) for row in items], next_cursor
