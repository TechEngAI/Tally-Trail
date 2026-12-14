"""Version 1 routers, one module per resource."""

from fastapi import APIRouter

from app.api.v1 import (
    assignments,
    auth,
    devices,
    elections,
    health,
    invite_accept,
    invites,
    me,
    org_uploads,
    orgs,
    platform_elections,
    platform_invites,
    platform_orgs,
    units,
    uploads,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(me.router)
api_router.include_router(orgs.router)
api_router.include_router(platform_orgs.router)
api_router.include_router(elections.router)
api_router.include_router(platform_elections.router)
api_router.include_router(invites.router)
api_router.include_router(platform_invites.router)
api_router.include_router(invite_accept.router)
api_router.include_router(devices.router)
api_router.include_router(assignments.router)
api_router.include_router(uploads.router)
api_router.include_router(org_uploads.router)
api_router.include_router(units.router)
