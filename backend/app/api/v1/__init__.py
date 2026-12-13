"""Version 1 routers, one module per resource."""

from fastapi import APIRouter

from app.api.v1 import auth, health, me, orgs, platform_orgs

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(me.router)
api_router.include_router(orgs.router)
api_router.include_router(platform_orgs.router)
