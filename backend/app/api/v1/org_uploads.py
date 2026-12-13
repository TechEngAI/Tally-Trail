"""GET /org/uploads (contract §8): ORG_ADMIN, own org only."""

from fastapi import APIRouter

from app.api.access import OrgAdminDep
from app.api.deps import SessionDep
from app.api.pagination import Page, PageParamsDep
from app.db.enums import UploadStatus
from app.schemas.upload import OrgUploadItem
from app.services import uploads as uploads_service

router = APIRouter(prefix="/org/uploads", tags=["uploads"])


@router.get("", response_model=Page[OrgUploadItem])
async def list_org_uploads(
    principal: OrgAdminDep,
    session: SessionDep,
    params: PageParamsDep,
    pu_id: str | None = None,
    status: UploadStatus | None = None,
    has_flags: bool | None = None,
) -> Page[OrgUploadItem]:
    items, next_cursor = await uploads_service.list_org_uploads(
        session, principal, pu_id, status, has_flags, params
    )
    return Page[OrgUploadItem](
        items=[
            OrgUploadItem(
                id=i.upload.id,
                pu_id=i.upload.pu_id,
                uploader=i.uploader,
                status=i.upload.status,
                is_late=i.upload.is_late,
                server_received_at=i.upload.server_received_at,
                flag_count=i.flag_count,
                max_severity=i.max_severity,
            )
            for i in items
        ],
        next_cursor=next_cursor,
    )
