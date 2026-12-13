"""POST /uploads, GET /uploads/{upload_id}, GET /uploads/{upload_id}/image (contract §8)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.access import OfficerDep, allow, public
from app.api.deps import SessionDep, SessionFactoryDep
from app.api.upload_form import read_upload_form
from app.core.errors import AppError, ErrorCode
from app.core.link_tokens import link_token_allows, make_link_token
from app.db.enums import UploadStatus, UserRole
from app.db.models import Flag, Upload, UploadField
from app.schemas.upload import (
    FieldOut,
    FlagOut,
    ReceiptEnvelope,
    TypedOut,
    UploadCreatedOut,
    UploadDetailOut,
    UploadSummaryOut,
)
from app.services import uploads as uploads_service
from app.services.auth import Principal

router = APIRouter(prefix="/uploads", tags=["uploads"])

OfficerOrAdminDep = Annotated[Principal, allow(UserRole.OFFICER, UserRole.ORG_ADMIN)]


async def upload_rate_limit(principal: OfficerDep, session_factory: SessionFactoryDep) -> None:
    """Check 1: every attempt counts (30 per minute per user), before the body is read."""
    await uploads_service.check_rate(session_factory, principal)


def summary_out(upload: Upload) -> UploadSummaryOut:
    return UploadSummaryOut(
        id=upload.id,
        pu_id=upload.pu_id,
        source=upload.source,
        status=upload.status,
        is_late=upload.is_late,
        server_received_at=upload.server_received_at,
    )


def _render(field: str, value: int | None) -> int | str | None:
    # pu_code is stored as its number and rendered as "SIM-#####" (contract v1.3 §8).
    if field == "pu_code" and value is not None:
        return f"SIM-{value:05d}"
    return value


def field_out(row: UploadField) -> FieldOut:
    return FieldOut(
        field=row.field,
        read1=_render(row.field, row.read1_value),
        read2=_render(row.field, row.read2_value),
        words=_render(row.field, row.words_value),
        typed=_render(row.field, row.typed_value),
        final=_render(row.field, row.final_value),
        confidence=row.confidence,  # CHECK constraint: HIGH or LOW
        verified=row.verified,
    )


def flag_out(flag: Flag) -> FlagOut:
    return FlagOut(
        id=flag.id,
        pu_id=flag.pu_id,
        upload_id=flag.upload_id,
        check_code=flag.check_code,
        rule_version=flag.rule_version,
        severity=flag.severity,
        status=flag.status,
        explanation=flag.explanation,
        benign_causes=list(flag.benign_causes),
        details=dict(flag.details),
        created_at=flag.created_at,
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=UploadCreatedOut,
    responses={200: {"model": UploadCreatedOut, "description": "Idempotent retry"}},
)
async def create_upload(
    principal: OfficerDep,
    _rate_limited: Annotated[None, Depends(upload_rate_limit)],
    request: Request,
    response: Response,
    session: SessionDep,
    session_factory: SessionFactoryDep,
) -> UploadCreatedOut:
    form = await read_upload_form(request)
    result = await uploads_service.create_upload(
        session,
        session_factory,
        principal,
        uploads_service.UploadRequest(
            image=form.image,
            capture=form.capture,
            signature=form.signature,
            image_too_large=form.image_too_large,
        ),
    )
    if result.replayed:
        response.status_code = status.HTTP_200_OK
    return UploadCreatedOut(
        upload=summary_out(result.upload),
        receipt=ReceiptEnvelope(
            receipt=result.receipt, key_id=result.key_id, server_signature=result.server_signature
        ),
    )


@router.get("/{upload_id}", response_model=UploadDetailOut)
async def get_upload(
    principal: OfficerOrAdminDep, session: SessionDep, upload_id: uuid.UUID
) -> UploadDetailOut:
    detail = await uploads_service.get_detail(session, principal, upload_id)
    upload = detail.upload
    token = make_link_token("img", upload.id)
    return UploadDetailOut(
        id=upload.id,
        pu_id=upload.pu_id,
        source=upload.source,
        uploader=detail.uploader,
        status=upload.status,
        is_late=upload.is_late,
        server_received_at=upload.server_received_at,
        device_time=upload.device_time,
        image_sha256=upload.image_sha256,
        image_url=f"/api/v1/uploads/{upload.id}/image?token={token}",
        typed=TypedOut(
            pu_code=upload.typed_pu_code,
            accredited=upload.typed_accredited,
            total_valid=upload.typed_total_valid,
            rejected=upload.typed_rejected,
            total_cast=upload.typed_total_cast,
        ),
        # fields stay [] until extraction has finished (contract §8)
        fields=[field_out(f) for f in detail.fields]
        if upload.status == UploadStatus.EXTRACTED
        else [],
        flags=[flag_out(f) for f in detail.flags],
    )


@router.get("/{upload_id}/image", dependencies=[public()])
async def get_upload_image(
    session: SessionDep, upload_id: uuid.UUID, token: str | None = None
) -> Response:
    """Signed link: a valid `img` token for exactly this upload, else NOT_FOUND."""
    if not link_token_allows(token, "img", upload_id):
        raise AppError(ErrorCode.NOT_FOUND, "The resource was not found.")
    data, content_type = await uploads_service.read_image_for_link(session, upload_id)
    return Response(
        content=data, media_type=content_type, headers={"Cache-Control": "private, no-store"}
    )
