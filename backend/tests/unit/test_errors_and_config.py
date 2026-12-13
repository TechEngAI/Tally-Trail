import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import ERROR_STATUS, AppError, ErrorCode

# Typed in from docs/api-contract.md §1.5, with the HTTP status of each code.
CONTRACT_CODES = {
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


def test_error_code_contains_every_contract_code() -> None:
    assert {c.value for c in ErrorCode} == set(CONTRACT_CODES)


def test_error_status_matches_contract() -> None:
    assert {c.value: s for c, s in ERROR_STATUS.items()} == CONTRACT_CODES


def test_app_error_picks_status_from_code() -> None:
    error = AppError(ErrorCode.SAME_APPROVER, "The admin who proposed an invite cannot approve it.")
    assert error.status == 409
    assert error.details is None


# ---- settings ------------------------------------------------------------------

SEED = "TsBY3O-xYjfg7kzobADmN7wUGUDnNwEyNi-JtxRRL7Y"
SECRET = "x" * 32


def _clear(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "TEST_DATABASE_URL", "JWT_SECRET", "SERVER_SIGNING_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_settings_fail_fast_outside_tests_when_required_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("APP_ENV", "local")
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        Settings()


def test_settings_load_when_required_present(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/tallytrail")
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("SERVER_SIGNING_KEY", SEED)
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")
    monkeypatch.setenv("GROQ_API_KEY", "")
    settings = Settings()
    assert settings.cors_origins == ["http://a.test", "http://b.test"]
    assert settings.groq_api_key is None
    assert settings.access_token_ttl_seconds == 900
    assert settings.effective_database_url.endswith("/tallytrail")
    assert SECRET not in repr(settings)


def test_settings_test_env_uses_test_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://u:p@db/tallytrail_test")
    assert Settings().effective_database_url.endswith("/tallytrail_test")


def test_short_jwt_secret_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings()


def test_signing_key_must_be_32_byte_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVER_SIGNING_KEY", "c2hvcnQ")
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings()


def test_empty_cors_origins_is_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "")
    assert Settings().cors_origins == []
