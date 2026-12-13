"""POST /devices (OFFICER); DELETE /devices/{device_id} (owner, or ORG_ADMIN of owner's org)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Response, status

from app.api.access import OfficerDep, allow
from app.api.deps import SessionDep
from app.db.enums import UserRole
from app.schemas.roster import DeviceIn, DeviceOut, device_out
from app.services import devices as devices_service
from app.services.auth import Principal

router = APIRouter(prefix="/devices", tags=["devices"])

OfficerOrAdminDep = Annotated[Principal, allow(UserRole.OFFICER, UserRole.ORG_ADMIN)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=DeviceOut)
async def register_device(principal: OfficerDep, session: SessionDep, body: DeviceIn) -> DeviceOut:
    return device_out(await devices_service.register(session, principal, body.public_key_jwk))


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_device(
    principal: OfficerOrAdminDep, session: SessionDep, device_id: uuid.UUID
) -> Response:
    await devices_service.revoke(session, principal, device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
