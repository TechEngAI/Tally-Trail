"""Error codes and the contract error shape (docs/api-contract.md §1.5)."""

from typing import Any

# Code -> HTTP status, copied from the contract's error table.
ERROR_STATUS: dict[str, int] = {
    "VALIDATION_FAILED": 422,
    "AUTH_REQUIRED": 401,
    "INVALID_CREDENTIALS": 401,
    "REFRESH_INVALID": 401,
    "FORBIDDEN": 403,
    "ORG_PENDING": 403,
    "ACCOUNT_DISABLED": 403,
    "NOT_FOUND": 404,
    "NOT_REVEALED": 409,
    "CONFLICT": 409,
    "SAME_APPROVER": 409,
    "INVITE_NOT_APPROVABLE": 409,
    "INVITE_CODE_INVALID": 400,
    "ROSTER_FROZEN": 409,
    "ALREADY_ASSIGNED": 409,
    "NOT_ASSIGNED": 403,
    "DEVICE_REVOKED": 403,
    "DEVICE_LIMIT": 409,
    "SIGNATURE_INVALID": 400,
    "METADATA_PRESENT": 400,
    "IMAGE_INVALID": 400,
    "DUPLICATE_IMAGE": 409,
    "UNIT_ALREADY_CLOSED": 409,
    "ALREADY_RESPONDED": 409,
    "ELECTION_NOT_ACTIVE": 409,
    "RATE_LIMITED": 429,
    "INTERNAL": 500,
}

# Messages used when an error is simulated with the X-Mock-Error header.
ERROR_MESSAGE: dict[str, str] = {
    "VALIDATION_FAILED": "The request failed validation.",
    "AUTH_REQUIRED": "A valid access token is required.",
    "INVALID_CREDENTIALS": "The identifier or secret is incorrect.",
    "REFRESH_INVALID": "The refresh token is not valid.",
    "FORBIDDEN": "You are not allowed to do this.",
    "ORG_PENDING": "Your organisation has not been approved yet.",
    "ACCOUNT_DISABLED": "This account is disabled.",
    "NOT_FOUND": "The resource was not found.",
    "NOT_REVEALED": "This unit has not been revealed yet.",
    "CONFLICT": "The data changed while you were working. Reload and try again.",
    "SAME_APPROVER": "The admin who proposed an invite cannot approve it.",
    "INVITE_NOT_APPROVABLE": "Only a proposed invite can be approved.",
    "INVITE_CODE_INVALID": "The invite code is not valid.",
    "ROSTER_FROZEN": "The roster is frozen; a reason of at least 10 characters is required.",
    "ALREADY_ASSIGNED": "Your organisation already has an active uploader for this unit.",
    "NOT_ASSIGNED": "You are not assigned to this unit.",
    "DEVICE_REVOKED": "This signing device is revoked or unknown.",
    "DEVICE_LIMIT": "You already have an active device. Revoke it first.",
    "SIGNATURE_INVALID": "The capture signature or image hash does not verify.",
    "METADATA_PRESENT": "The image contains location or device metadata.",
    "IMAGE_INVALID": "The image must be a readable JPEG or PNG of at most 8 MB.",
    "DUPLICATE_IMAGE": "This image has already been uploaded for this unit.",
    "UNIT_ALREADY_CLOSED": "This unit is already closed.",
    "ALREADY_RESPONDED": "You have already responded to this closure.",
    "ELECTION_NOT_ACTIVE": "This is not allowed in the current election phase.",
    "RATE_LIMITED": "Too many requests. Try again later.",
    "INTERNAL": "An unexpected error occurred.",
}

RETRY_AFTER_SECONDS = 60


class MockError(Exception):
    """An error rendered in the contract's error shape."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        details: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = ERROR_STATUS[code]
        self.message = message or ERROR_MESSAGE[code]
        self.details = details


def error_body(
    code: str, message: str, request_id: str, details: list[dict[str, str]] | None
) -> dict[str, Any]:
    """Build the contract error envelope."""
    return {
        "error": {"code": code, "message": message, "request_id": request_id, "details": details}
    }
