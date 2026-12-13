"""Login identifier normalisation (pure)."""

import re
from dataclasses import dataclass
from typing import Literal

from app.core.errors import AppError, ErrorCode

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")


@dataclass(frozen=True)
class Identifier:
    kind: Literal["email", "phone"]
    value: str


def _invalid(issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED,
        "The request failed validation.",
        details=[{"field": "identifier", "issue": issue}],
    )


def normalise_email(raw: str, field: str = "email") -> str:
    """Trimmed, lowercased email. Raises AppError(VALIDATION_FAILED) naming `field`."""
    email = raw.strip().lower()
    if not EMAIL_PATTERN.match(email):
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "The request failed validation.",
            details=[{"field": field, "issue": "must be a valid email address"}],
        )
    return email


def normalise_phone(raw: str, field: str = "phone") -> str:
    """E.164 phone with spaces removed. Raises AppError(VALIDATION_FAILED) naming `field`."""
    phone = re.sub(r"\s+", "", raw)
    if not PHONE_PATTERN.match(phone):
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "The request failed validation.",
            details=[
                {"field": field, "issue": "must be an E.164 phone number such as +2348030000001"}
            ],
        )
    return phone


def normalise_identifier(raw: str) -> Identifier:
    """Email (contains @): trimmed and lowercased. Otherwise E.164 phone with spaces removed.

    Raises AppError(VALIDATION_FAILED) with details on field "identifier".
    """
    if "@" in raw:
        email = raw.strip().lower()
        if not EMAIL_PATTERN.match(email):
            raise _invalid("must be a valid email address")
        return Identifier("email", email)
    phone = re.sub(r"\s+", "", raw)
    if not PHONE_PATTERN.match(phone):
        raise _invalid("must be an email address or an E.164 phone number such as +2348030000001")
    return Identifier("phone", phone)
