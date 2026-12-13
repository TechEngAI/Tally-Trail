"""Error codes (contract §1.5), AppError and the exception handlers that render the error shape."""

from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_request_id


class ErrorCode(StrEnum):
    VALIDATION_FAILED = "VALIDATION_FAILED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    REFRESH_INVALID = "REFRESH_INVALID"
    FORBIDDEN = "FORBIDDEN"
    ORG_PENDING = "ORG_PENDING"
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
    NOT_FOUND = "NOT_FOUND"
    NOT_REVEALED = "NOT_REVEALED"
    CONFLICT = "CONFLICT"
    SAME_APPROVER = "SAME_APPROVER"
    INVITE_NOT_APPROVABLE = "INVITE_NOT_APPROVABLE"
    INVITE_CODE_INVALID = "INVITE_CODE_INVALID"
    ROSTER_FROZEN = "ROSTER_FROZEN"
    ALREADY_ASSIGNED = "ALREADY_ASSIGNED"
    NOT_ASSIGNED = "NOT_ASSIGNED"
    DEVICE_REVOKED = "DEVICE_REVOKED"
    DEVICE_LIMIT = "DEVICE_LIMIT"
    SIGNATURE_INVALID = "SIGNATURE_INVALID"
    METADATA_PRESENT = "METADATA_PRESENT"
    IMAGE_INVALID = "IMAGE_INVALID"
    DUPLICATE_IMAGE = "DUPLICATE_IMAGE"
    UNIT_ALREADY_CLOSED = "UNIT_ALREADY_CLOSED"
    ALREADY_RESPONDED = "ALREADY_RESPONDED"
    ELECTION_NOT_ACTIVE = "ELECTION_NOT_ACTIVE"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL = "INTERNAL"


ERROR_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.AUTH_REQUIRED: 401,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.REFRESH_INVALID: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.ORG_PENDING: 403,
    ErrorCode.ACCOUNT_DISABLED: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.NOT_REVEALED: 409,
    ErrorCode.CONFLICT: 409,
    ErrorCode.SAME_APPROVER: 409,
    ErrorCode.INVITE_NOT_APPROVABLE: 409,
    ErrorCode.INVITE_CODE_INVALID: 400,
    ErrorCode.ROSTER_FROZEN: 409,
    ErrorCode.ALREADY_ASSIGNED: 409,
    ErrorCode.NOT_ASSIGNED: 403,
    ErrorCode.DEVICE_REVOKED: 403,
    ErrorCode.DEVICE_LIMIT: 409,
    ErrorCode.SIGNATURE_INVALID: 400,
    ErrorCode.METADATA_PRESENT: 400,
    ErrorCode.IMAGE_INVALID: 400,
    ErrorCode.DUPLICATE_IMAGE: 409,
    ErrorCode.UNIT_ALREADY_CLOSED: 409,
    ErrorCode.ALREADY_RESPONDED: 409,
    ErrorCode.ELECTION_NOT_ACTIVE: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INTERNAL: 500,
}

INTERNAL_MESSAGE = "An unexpected error occurred."


class AppError(Exception):
    """A business error rendered in the contract error shape.

    The HTTP status defaults to the contract's status for `code`.
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        status: int | None = None,
        details: list[dict[str, str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status if status is not None else ERROR_STATUS[code]
        self.details = details
        self.headers = headers


def error_response(
    code: ErrorCode,
    message: str,
    status: int,
    details: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Render the contract error body with the current request ID."""
    body = {
        "error": {
            "code": code.value,
            "message": message,
            "request_id": get_request_id(),
            "details": details,
        }
    }
    return JSONResponse(body, status_code=status, headers=headers)


def _field_path(loc: tuple[int | str, ...]) -> str:
    # Drop the location prefix FastAPI adds ("body", "query", "path", ...).
    parts = list(loc)
    if parts and parts[0] in {"body", "query", "path", "header", "cookie"}:
        parts = parts[1:]
    return ".".join(str(p) for p in parts) or str(loc[0] if loc else "")


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 (registered for AppError only)
    return error_response(exc.code, exc.message, exc.status, exc.details, exc.headers)


async def _validation_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101 (registered for this type only)
    details = [
        {"field": _field_path(tuple(err.get("loc", ()))), "issue": str(err.get("msg", ""))}
        for err in exc.errors()
    ]
    return error_response(
        ErrorCode.VALIDATION_FAILED,
        "The request failed validation.",
        ERROR_STATUS[ErrorCode.VALIDATION_FAILED],
        details,
    )


async def _http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101 (registered for this type only)
    if exc.status_code in (404, 405):
        return error_response(ErrorCode.NOT_FOUND, "The resource was not found.", 404)
    return error_response(ErrorCode.INTERNAL, INTERNAL_MESSAGE, 500)


def register_exception_handlers(app: FastAPI) -> None:
    """Install handlers for AppError, validation errors and 404/405.

    Unhandled exceptions are turned into 500 INTERNAL by the request middleware in app.main,
    so the response still carries X-Request-ID.
    """
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
