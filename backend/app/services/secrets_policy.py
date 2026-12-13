"""PIN and password rules for accepting an invite (contract §7), pure."""

import re

from app.core.errors import AppError, ErrorCode

PIN_PATTERN = re.compile(r"^\d{6}$")
WEAK_PINS = frozenset({"123456", "654321"})
PASSWORD_MIN = 12
PASSWORD_MAX = 128


def _invalid(issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED,
        "The request failed validation.",
        details=[{"field": "secret", "issue": issue}],
    )


def validate_pin(pin: str) -> None:
    """Exactly 6 digits, not all the same, not 123456 or 654321. Raises VALIDATION_FAILED."""
    if not PIN_PATTERN.match(pin):
        raise _invalid("PIN must be exactly 6 digits")
    if len(set(pin)) == 1:
        raise _invalid("PIN must not repeat one digit")
    if pin in WEAK_PINS:
        raise _invalid("PIN is too easy to guess")


def validate_password(password: str) -> None:
    """12–128 characters. Raises VALIDATION_FAILED."""
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise _invalid("password must be 12–128 characters")
