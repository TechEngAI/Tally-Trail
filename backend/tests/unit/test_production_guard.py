"""Production refuses the public values published in .env.example."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import EXAMPLE_JWT_SECRET, PUBLISHED_DEV_SIGNING_KEY, Settings

# Repo root locally and in CI; "/" in the api-test container, which mounts /.env.example.
ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"

REAL_SEED = "TsBY3O-xYjfg7kzobADmN7wUGUDnNwEyNi-JtxRRL7Y"
REAL_SECRET = "a-real-random-secret-that-is-long-enough-0123456789"  # noqa: S105 (test value)


def _env_example_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


@pytest.fixture
def production_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/tallytrail")
    monkeypatch.setenv("JWT_SECRET", REAL_SECRET)
    monkeypatch.setenv("SERVER_SIGNING_KEY", REAL_SEED)
    return monkeypatch


def test_guard_constants_match_env_example() -> None:
    values = _env_example_values()
    assert values["SERVER_SIGNING_KEY"] == PUBLISHED_DEV_SIGNING_KEY
    assert values["JWT_SECRET"] == EXAMPLE_JWT_SECRET


def test_production_refuses_published_dev_seed(production_env: pytest.MonkeyPatch) -> None:
    production_env.setenv("SERVER_SIGNING_KEY", PUBLISHED_DEV_SIGNING_KEY)
    with pytest.raises(ValidationError, match="SERVER_SIGNING_KEY is the public dev seed"):
        Settings()


def test_production_refuses_example_jwt_secret(production_env: pytest.MonkeyPatch) -> None:
    production_env.setenv("JWT_SECRET", EXAMPLE_JWT_SECRET)
    with pytest.raises(ValidationError, match="JWT_SECRET is the example value"):
        Settings()


def test_production_accepts_real_values(production_env: pytest.MonkeyPatch) -> None:
    settings = Settings()
    assert settings.app_env == "production"


@pytest.mark.parametrize("env", ["local", "test"])
def test_dev_values_allowed_outside_production(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/tallytrail")
    monkeypatch.setenv("JWT_SECRET", EXAMPLE_JWT_SECRET)
    monkeypatch.setenv("SERVER_SIGNING_KEY", PUBLISHED_DEV_SIGNING_KEY)
    assert Settings().server_signing_key is not None


def test_settings_errors_never_echo_secret_values(production_env: pytest.MonkeyPatch) -> None:
    production_env.setenv("JWT_SECRET", EXAMPLE_JWT_SECRET)
    with pytest.raises(ValidationError) as excinfo:
        Settings()
    message = str(excinfo.value)
    assert EXAMPLE_JWT_SECRET not in message
    assert REAL_SEED not in message


def test_short_secret_error_does_not_echo_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "short-but-secret")
    with pytest.raises(ValidationError) as excinfo:
        Settings()
    assert "short-but-secret" not in str(excinfo.value)
