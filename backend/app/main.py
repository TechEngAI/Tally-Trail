"""FastAPI application factory for TallyTrail."""

import logging
import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.errors import (
    ERROR_STATUS,
    INTERNAL_MESSAGE,
    ErrorCode,
    error_response,
    register_exception_handlers,
)
from app.core.logging import (
    configure_logging,
    reset_request_id,
    resolve_request_id,
    set_request_id,
)

access_logger = logging.getLogger("tallytrail.access")
error_logger = logging.getLogger("tallytrail.error")


class RequestContextMiddleware:
    """Assigns the request ID, sets X-Request-ID, writes one access log line per request,
    and turns unhandled exceptions into 500 INTERNAL (traceback logged, never returned).

    Request bodies and the Authorization header are never logged.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = resolve_request_id(Headers(scope=scope).get("x-request-id"))
        token = set_request_id(request_id)
        started_at = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            error_logger.exception("unhandled error")
            if response_started:
                raise
            response = error_response(
                ErrorCode.INTERNAL, INTERNAL_MESSAGE, ERROR_STATUS[ErrorCode.INTERNAL]
            )
            await response(scope, receive, send_with_id)
        finally:
            access_logger.info(
                "request",
                extra={
                    "path": scope.get("path"),
                    "method": scope.get("method"),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
                },
            )
            reset_request_id(token)


def create_app() -> FastAPI:
    """Build the FastAPI application: settings, logging, middleware, error handlers and routes."""
    settings = get_settings()
    configure_logging(settings.log_level)
    is_production = settings.app_env == "production"

    application = FastAPI(
        title="TallyTrail API",
        version=settings.app_version,
        openapi_url="/api/v1/openapi.json",
        docs_url=None if is_production else "/api/v1/docs",
        redoc_url=None,
    )
    register_exception_handlers(application)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    # Added last so it is the outermost middleware and every response gets X-Request-ID.
    application.add_middleware(RequestContextMiddleware)
    application.include_router(api_router)
    return application


app = create_app()
