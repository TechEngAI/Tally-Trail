"""GET /api/v1/health (Public)."""

from fastapi import APIRouter, Response

from app.api.access import public
from app.api.deps import EngineDep, SettingsDep
from app.schemas.health import HealthOut
from app.services.health import check_health

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthOut,
    responses={503: {"model": HealthOut}},
    dependencies=[public()],
)
async def health(response: Response, engine: EngineDep, settings: SettingsDep) -> HealthOut:
    result = await check_health(engine, settings.app_version)
    if result.status == "degraded":
        response.status_code = 503
    return HealthOut(
        status=result.status, db=result.db, queue_depth=result.queue_depth, version=result.version
    )
