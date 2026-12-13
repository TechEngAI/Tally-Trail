"""TallyTrail mock API: returns the contract's example responses from fixtures/*.json.

Throwaway server for web and mobile development. No persistence, no real validation or signatures.
"""

import io
import json
import logging
import struct
import uuid
import zipfile
import zlib
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from mock_api.errors import ERROR_STATUS, RETRY_AFTER_SECONDS, MockError, error_body
from mock_api.routes import ROUTES, Route

API_PREFIX = "/api/v1"
FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
ROLES = ("OFFICER", "ORG_ADMIN", "PLATFORM_ADMIN")
DEFAULT_ROLE = "OFFICER"

# JSON fixture content is untyped by nature.
Json = Any

logger = logging.getLogger("tallytrail.mock_api")
_request_id: ContextVar[str] = ContextVar("request_id", default="")

Handler = Callable[[Request], Awaitable[Response]]


def load_fixture(name: str) -> Json:
    """Read a fixture on every call so edits apply without a restart."""
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text("utf-8"))


def _valid_uuid(value: str | None) -> bool:
    if not value:
        return False
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _error_response(error: MockError) -> JSONResponse:
    headers = {"Retry-After": str(RETRY_AFTER_SECONDS)} if error.code == "RATE_LIMITED" else None
    return JSONResponse(
        error_body(error.code, error.message, _request_id.get(), error.details),
        status_code=error.status,
        headers=headers,
    )


def _bearer_token(request: Request) -> str | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _simulated_error(request: Request) -> MockError | None:
    code = request.headers.get("x-mock-error")
    if code is None:
        return None
    code = code.strip().upper()
    if code not in ERROR_STATUS:
        return MockError(
            "VALIDATION_FAILED",
            details=[{"field": "X-Mock-Error", "issue": f"unknown error code {code!r}"}],
        )
    if code == "VALIDATION_FAILED":
        return MockError(
            code, details=[{"field": "example", "issue": "simulated validation error"}]
        )
    return MockError(code)


async def _json_body(request: Request) -> dict[str, Json]:
    try:
        body = await request.json()
    except ValueError as exc:
        raise MockError(
            "VALIDATION_FAILED", details=[{"field": "body", "issue": "must be a JSON object"}]
        ) from exc
    if not isinstance(body, dict):
        raise MockError(
            "VALIDATION_FAILED", details=[{"field": "body", "issue": "must be a JSON object"}]
        )
    return body


def _token_body(role: str) -> dict[str, Json]:
    login = load_fixture("post_auth_login")
    body: dict[str, Json] = dict(login["body"])
    body["access_token"] = login["access_tokens"][role]
    body["refresh_token"] = login["refresh_tokens"][role]
    body["user"] = load_fixture("get_me")[role]
    return body


def _role_for_token(token: str | None, kind: str) -> str:
    tokens: dict[str, str] = load_fixture("post_auth_login")[kind]
    for role, known in tokens.items():
        if token == known:
            return role
    return DEFAULT_ROLE


# ---- special-case bodies ---------------------------------------------------


async def _login(request: Request) -> Json:
    body = await _json_body(request)
    identifier = body.get("identifier")
    if not isinstance(identifier, str) or not isinstance(body.get("secret"), str):
        raise MockError(
            "VALIDATION_FAILED",
            details=[{"field": "identifier", "issue": "identifier and secret are required"}],
        )
    role = load_fixture("post_auth_login")["identifiers"].get(identifier.strip().lower())
    if role is None:
        raise MockError("INVALID_CREDENTIALS")
    return _token_body(role)


async def _refresh(request: Request) -> Json:
    body = await _json_body(request)
    token = body.get("refresh_token")
    return _token_body(_role_for_token(token if isinstance(token, str) else None, "refresh_tokens"))


async def _accept(request: Request) -> Json:
    body = await _json_body(request)
    secret = body.get("secret")
    is_pin = isinstance(secret, str) and len(secret) == 6 and secret.isdigit()
    return _token_body("OFFICER" if is_pin else "ORG_ADMIN")


async def _me(request: Request) -> Json:
    return load_fixture("get_me")[_role_for_token(_bearer_token(request), "access_tokens")]


async def _uploads(request: Request) -> Json:
    if not request.headers.get("content-type", "").startswith("multipart/form-data"):
        raise MockError(
            "VALIDATION_FAILED",
            details=[{"field": "body", "issue": "must be multipart/form-data"}],
        )
    await request.body()  # Accept and discard the parts; signatures are not checked.
    return load_fixture("post_uploads")


BODY_HANDLERS: dict[str, Callable[[Request], Awaitable[Json]]] = {
    "post_auth_login": _login,
    "post_auth_refresh": _refresh,
    "post_invites_accept": _accept,
    "get_me": _me,
    "post_uploads": _uploads,
}


def placeholder_png(width: int, height: int) -> bytes:
    """A plain grey PNG, built without an imaging library."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\xc8" * width for _ in range(height))  # filter byte + grey pixels
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit greyscale
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _binary_response(route: Route) -> Response | None:
    if route.fixture == "get_upload_image":
        meta = load_fixture(route.fixture)
        return Response(
            placeholder_png(meta["width"], meta["height"]), media_type=meta["content_type"]
        )
    if route.fixture == "get_org_export_download":
        meta = load_fixture(route.fixture)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in meta["files"].items():
                archive.writestr(name, text)
        return Response(
            buffer.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{meta["filename"]}"'},
        )
    return None


def make_handler(route: Route) -> Handler:
    """Build the endpoint function for one contract route."""

    async def handler(request: Request) -> Response:
        simulated = _simulated_error(request)
        if simulated is not None:
            raise simulated
        if not route.public and _bearer_token(request) is None:
            raise MockError("AUTH_REQUIRED")
        if route.fixture is None:
            return Response(status_code=route.status)
        binary = _binary_response(route)
        if binary is not None:
            return binary
        special = BODY_HANDLERS.get(route.fixture)
        body = await special(request) if special else load_fixture(route.fixture)
        return JSONResponse(body, status_code=route.status)

    handler.__name__ = f"{route.method.lower()}_{route.fixture or 'no_content'}"
    return handler


def create_app() -> FastAPI:
    """Build the mock API app with every contract route."""
    app = FastAPI(
        title="TallyTrail mock API",
        version="1.0.0",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id")
        request_id = incoming if incoming and _valid_uuid(incoming) else str(uuid.uuid4())
        token = _request_id.set(request_id)
        try:
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("unhandled error request_id=%s", request_id)
                response = _error_response(MockError("INTERNAL"))
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            _request_id.reset(token)

    @app.exception_handler(MockError)
    async def mock_error_handler(_: Request, exc: MockError) -> JSONResponse:
        return _error_response(exc)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code in (404, 405):
            return _error_response(MockError("NOT_FOUND"))
        return _error_response(MockError("INTERNAL"))

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"field": ".".join(str(p) for p in err["loc"]), "issue": str(err["msg"])}
            for err in exc.errors()
        ]
        return _error_response(MockError("VALIDATION_FAILED", details=details))

    for route in ROUTES:
        app.add_api_route(
            API_PREFIX + route.path,
            make_handler(route),
            methods=[route.method],
            status_code=route.status,
        )
    return app


app = create_app()
