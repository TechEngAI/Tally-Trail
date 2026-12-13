"""Application settings, read from environment variables (documented in .env.example)."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.encoding import b64url_decode

AppEnv = Literal["local", "test", "production"]
OcrProvider = Literal["groq", "anthropic", "fake"]

# Values published in .env.example. They are public, so production must refuse them.
# Not secrets: these constants exist only to be rejected (a test keeps them in sync with the file).
PUBLISHED_DEV_SIGNING_KEY = "-V4CU1hNVKCmMuOhCv7IoN6SUWapAmDuWLmFSCWFK8U"
EXAMPLE_JWT_SECRET = "replace-with-a-random-secret-of-at-least-32-bytes"  # noqa: S105

_OPTIONAL_FIELDS = (
    "database_url",
    "test_database_url",
    "jwt_secret",
    "server_signing_key",
    "groq_api_key",
    "anthropic_api_key",
    "ocr_read1_model",
    "ocr_read2_model",
    "anthropic_model",
    "anchor_repo",
    "anchor_token",
)


class Settings(BaseSettings):
    """All runtime configuration. Required values are enforced unless APP_ENV is "test"."""

    # hide_input_in_errors: validation errors must never echo secrets back into logs.
    model_config = SettingsConfigDict(
        case_sensitive=False, extra="ignore", hide_input_in_errors=True
    )

    app_env: AppEnv = "local"
    app_version: str = "1.0.0"
    database_url: str | None = None
    test_database_url: str | None = None
    jwt_secret: SecretStr | None = None
    access_token_ttl_seconds: int = Field(default=900, gt=0)
    refresh_token_ttl_seconds: int = Field(default=604800, gt=0)
    server_signing_key: SecretStr | None = None
    server_key_id: str = "srv-2026-12"
    storage_dir: Path = Path("/app/storage")
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    log_level: str = "INFO"
    trust_proxy_headers: bool = False
    worker_concurrency: int = Field(default=4, ge=1, le=64)
    worker_poll_seconds: float = Field(default=1.0, gt=0)
    worker_stale_seconds: int = Field(default=600, ge=1)
    groq_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    # OCR (AI-02): two independent reads per sheet. Models come from settings, never from code;
    # a missing model is reported when a slot's client is built (app.ocr.client.client_for_slot).
    ocr_read1_provider: OcrProvider = "groq"
    ocr_read1_model: str | None = None
    ocr_read2_provider: OcrProvider = "groq"
    ocr_read2_model: str | None = None
    ocr_cache: bool = True
    anthropic_model: str | None = None
    anchor_repo: str | None = None
    anchor_token: SecretStr | None = None

    @field_validator(*_OPTIONAL_FIELDS, mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("log_level")
    @classmethod
    def _upper_level(cls, value: str) -> str:
        return value.upper()

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_length(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        return value

    @field_validator("server_signing_key")
    @classmethod
    def _signing_key_is_seed(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            try:
                seed = b64url_decode(value.get_secret_value())
            except ValueError as exc:
                raise ValueError("SERVER_SIGNING_KEY must be base64url") from exc
            if len(seed) != 32:
                raise ValueError("SERVER_SIGNING_KEY must decode to 32 bytes")
        return value

    @model_validator(mode="after")
    def _required_values(self) -> Self:
        if self.app_env == "test":
            if self.test_database_url is None:
                raise ValueError("TEST_DATABASE_URL is required when APP_ENV=test")
            return self
        missing = [
            name.upper()
            for name in ("database_url", "jwt_secret", "server_signing_key")
            if getattr(self, name) is None
        ]
        if missing:
            raise ValueError(f"missing required settings: {', '.join(missing)}")
        if self.app_env == "production":
            self._refuse_published_values()
        return self

    def _refuse_published_values(self) -> None:
        signing_key = self.server_signing_key
        if signing_key is not None and signing_key.get_secret_value() == PUBLISHED_DEV_SIGNING_KEY:
            raise ValueError(
                "SERVER_SIGNING_KEY is the public dev seed from .env.example; refusing to start "
                "in production. Generate a new key: python -m app.cli gen-server-key"
            )
        jwt_secret = self.jwt_secret
        if jwt_secret is not None and jwt_secret.get_secret_value() == EXAMPLE_JWT_SECRET:
            raise ValueError(
                "JWT_SECRET is the example value from .env.example; refusing to start in "
                "production. Set a random secret of at least 32 bytes."
            )

    @property
    def effective_database_url(self) -> str:
        """The database the app connects to: TEST_DATABASE_URL in tests, else DATABASE_URL."""
        url = self.test_database_url if self.app_env == "test" else self.database_url
        if url is None:  # unreachable after validation; kept for type narrowing
            raise RuntimeError("database URL not configured")
        return url


@lru_cache
def get_settings() -> Settings:
    """Load settings once. Raises pydantic.ValidationError if a required value is missing."""
    return Settings()
