"""Auth requests and the token response (contract §4)."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.user import UserMe, user_me
from app.services.auth import AuthResult


class LoginIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=320)
    secret: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class LogoutIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105 (token type, not a secret)
    expires_in: int
    refresh_token: str
    refresh_expires_in: int
    user: UserMe


def token_out(result: AuthResult) -> TokenOut:
    """Map a login/refresh result to the contract body."""
    return TokenOut(
        access_token=result.access_token,
        expires_in=result.expires_in,
        refresh_token=result.refresh_token,
        refresh_expires_in=result.refresh_expires_in,
        user=user_me(result.profile),
    )
